<?php
declare(strict_types=1);

namespace OCA\GravitasCanonical\Listener;

use OCP\EventDispatcher\Event;
use OCP\EventDispatcher\IEventListener;
use OCP\Files\Events\Node\AbstractNodeEvent;
use OCP\Files\Events\Node\AbstractNodesEvent;
use OCP\Files\Events\Node\NodeCopiedEvent;
use OCP\Files\Events\Node\NodeCreatedEvent;
use OCP\Files\Events\Node\NodeDeletedEvent;
use OCP\Files\Events\Node\NodeRenamedEvent;
use OCP\Files\Events\Node\NodeTouchedEvent;
use OCP\Files\Events\Node\NodeWrittenEvent;
use OCP\Files\Node;
use OCP\Http\Client\IClientService;
use OCP\IConfig;
use Psr\Log\LoggerInterface;

/**
 * Delivers only explicitly filed Team Ideas native file events.
 *
 * The listener sends identity and event metadata, never note contents or
 * credentials. The backend performs the authenticated read and three-way
 * merge after validating the signed envelope.
 */
class StudioIdeaNoteEventListener implements IEventListener {
    private const APP_ID = 'gravitascanonical';
    private const ROOT = 'GraviQuest Team Ideas';

    public function __construct(
        private IConfig $config,
        private IClientService $clients,
        private LoggerInterface $logger,
    ) {
    }

    public function handle(Event $event): void {
        $type = $this->eventType($event);
        if ($type === null) return;
        $source = null;
        $target = null;
        if ($event instanceof AbstractNodesEvent) {
            $source = $event->getSource();
            $target = $event->getTarget();
        } elseif ($event instanceof AbstractNodeEvent) {
            $source = $event->getNode();
        } else {
            return;
        }
        $node = $type === 'copied' ? ($target ?: $source) : ($source ?: $target);
        if (!$node instanceof Node) return;
        $location = $this->locate($node);
        if ($location === null && $type === 'renamed' && $target instanceof Node) {
            $node = $target;
            $location = $this->locate($node);
        }
        if ($location === null) return;
        $payload = [
            'event_id' => $this->uuid(),
            'event_type' => $type,
            'file_id' => $location['file_id'],
            'native_path' => $location['path'],
            'occurred_at' => microtime(true),
        ];
        try {
            $owner = method_exists($node, 'getOwner') ? $node->getOwner() : null;
            if ($owner && method_exists($owner, 'getUID')) {
                $payload['owner_uid'] = (string)$owner->getUID();
            }
        } catch (\Throwable) {
            // Owner resolution is optional for existing linked events. The
            // signed receiver will safely defer unowned creation events to
            // the bounded recovery pass.
        }
        $this->deliver($payload);
    }

    private function eventType(Event $event): ?string {
        if ($event instanceof NodeCreatedEvent) return 'created';
        if ($event instanceof NodeWrittenEvent) return 'written';
        if ($event instanceof NodeTouchedEvent) return 'touched';
        if ($event instanceof NodeDeletedEvent) return 'deleted';
        if ($event instanceof NodeRenamedEvent) return 'renamed';
        if ($event instanceof NodeCopiedEvent) return 'copied';
        return null;
    }

    private function locate(Node $node): ?array {
        try {
            $path = trim($node->getPath(), '/');
            $fileId = (string)$node->getId();
        } catch (\Throwable) {
            return null;
        }
        if ($fileId === '' || !preg_match('/^[1-9][0-9]{0,18}$/D', $fileId)) return null;
        $segments = explode('/', $path);
        $matched = false;
        foreach ($segments as $segment) {
            if ($segment === self::ROOT) {
                $matched = true;
                break;
            }
        }
        if (!$matched) return null;
        return ['file_id' => $fileId, 'path' => $path];
    }

    private function deliver(array $payload): void {
        $routes = json_decode($this->config->getAppValue(self::APP_ID, 'studio_idea_event_routes', '{}'), true);
        $environment = $this->config->getAppValue(self::APP_ID, 'studio_idea_environment', '');
        $endpoints = [
            'production' => 'https://graviquest.com/api/nextcloud/idea-events/',
            'staging' => 'https://staging.graviquest.com/api/nextcloud/idea-events/',
        ];
        if (!isset($endpoints[$environment]) || !is_array($routes)
            || array_keys($routes) !== [$environment]
            || ($routes[$environment]['url'] ?? null) !== $endpoints[$environment]) return;
        foreach ($routes as $destination => $route) {
            if (!is_array($route) || !is_string($route['url'] ?? null)
                || !is_string($route['secret'] ?? null)
                || preg_match('/^[0-9a-f]{64}$/D', $route['secret']) !== 1) {
                $this->logger->warning('Idea Bank event route is invalid.');
                continue;
            }
            $parts = parse_url($route['url']);
            if (!is_array($parts) || ($parts['scheme'] ?? '') !== 'https' || empty($parts['host'])
                || isset($parts['user']) || isset($parts['pass'])) {
                $this->logger->error('Idea Bank event route must use HTTPS.');
                continue;
            }
            try {
                $body = json_encode($payload, JSON_UNESCAPED_SLASHES | JSON_THROW_ON_ERROR);
                $timestamp = (string)time();
                $response = $this->clients->newClient()->post($route['url'], [
                    'body' => $body,
                    'headers' => [
                        'Content-Type' => 'application/json',
                        'X-Gravitas-Timestamp' => $timestamp,
                        'X-Gravitas-Signature' => 'sha256=' . hash_hmac('sha256', $timestamp . '.' . $body, $route['secret']),
                        'X-Gravitas-Event-Id' => $payload['event_id'],
                    ],
                    'timeout' => 3,
                    'allow_redirects' => false,
                    'http_errors' => false,
                ]);
                if ($response->getStatusCode() >= 200 && $response->getStatusCode() < 300) continue;
            } catch (\Throwable $error) {
                $this->logger->warning('Idea Bank event delivery failed without logging note content.');
            }
            $this->logger->warning('Idea Bank event delivery deferred for {destination}.', ['destination' => (string)$destination]);
        }
    }

    private function uuid(): string {
        $hex = bin2hex(random_bytes(16));
        return substr($hex, 0, 8) . '-' . substr($hex, 8, 4) . '-4'
            . substr($hex, 13, 3) . '-a' . substr($hex, 17, 3) . '-' . substr($hex, 20, 12);
    }
}
