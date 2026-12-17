<?php
declare(strict_types=1);

namespace OCA\GravitasCanonical\Listener;

use OCA\GravitasCanonical\BackgroundJob\RetryEssayEventDelivery;
use OCP\BackgroundJob\IJobList;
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

class EssayFileEventListener implements IEventListener {
    private const APP_ID = 'gravitascanonical';
    private const SOURCE_DIR = '02_Working/Research/notes/Challenges_of_AI_in_Research';

    public function __construct(
        private IConfig $config,
        private IClientService $clients,
        private IJobList $jobs,
        private LoggerInterface $logger,
    ) {
    }

    public function handle(Event $event): void {
        $type = $this->eventType($event);
        if ($type === null) {
            return;
        }

        $sourceNode = null;
        $targetNode = null;
        if ($event instanceof AbstractNodesEvent) {
            $sourceNode = $event->getSource();
            $targetNode = $event->getTarget();
        } elseif ($event instanceof AbstractNodeEvent) {
            $sourceNode = $event->getNode();
        } else {
            return;
        }

        $source = $sourceNode ? $this->locate($sourceNode) : null;
        $target = $targetNode ? $this->locate($targetNode) : null;
        if (!$source && !$target) {
            return;
        }

        $projectIds = [];
        foreach ([$source, $target] as $location) {
            if ($location !== null) {
                $projectIds[$location['project_id']] = true;
            }
        }

        foreach (array_keys($projectIds) as $projectId) {
            $sourcePath = $source && $source['project_id'] === $projectId ? $source['path'] : '';
            $targetPath = $target && $target['project_id'] === $projectId ? $target['path'] : '';
            if ($type === 'copied') {
                $sourcePath = '';
            }
            $node = $type === 'copied' ? ($targetNode ?: $sourceNode) : ($sourceNode ?: $targetNode);
            $fileId = '';
            if ($node !== null) {
                try {
                    $fileId = (string)$node->getId();
                } catch (\Throwable) {
                    $fileId = '';
                }
            }
            $this->deliver((int)$projectId, $type, $sourcePath, $targetPath, $fileId);
        }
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
            $parts = explode('/', trim($node->getPath(), '/'));
        } catch (\Throwable) {
            return null;
        }
        foreach ($parts as $index => $part) {
            if (!preg_match('/^GRV-([0-9]{6,})$/D', $part, $match)) {
                continue;
            }
            $relative = implode('/', array_slice($parts, $index + 1));
            if (!$this->isEssayPath($relative)) {
                return null;
            }
            return ['project_id' => (int)$match[1], 'path' => $part . '/' . $relative];
        }
        return null;
    }

    private function isEssayPath(string $path): bool {
        if (!str_starts_with($path, self::SOURCE_DIR . '/')) {
            return false;
        }
        if (str_ends_with(strtolower($path), '.md')) {
            return true;
        }
        return str_starts_with($path, self::SOURCE_DIR . '/figures/')
            && preg_match('/\.(svg|jpg)$/iD', $path) === 1;
    }

    private function deliver(
        int $projectId,
        string $type,
        string $sourcePath,
        string $targetPath,
        string $fileId,
    ): void {
        $routes = json_decode(
            $this->config->getAppValue(self::APP_ID, 'essay_event_routes', '{}'),
            true,
        );
        $destinations = is_array($routes) ? ($routes[(string)$projectId] ?? []) : [];
        if (!is_array($destinations) || $destinations === []) {
            return;
        }
        if (isset($destinations['url'])) {
            $destinations = ['default' => $destinations];
        }

        $payload = [
            'event_id' => $this->uuid(),
            'project_id' => $projectId,
            'event_type' => $type,
            'source_path' => $sourcePath,
            'target_path' => $targetPath,
            'file_id' => $fileId,
            'occurred_at' => microtime(true),
        ];
        foreach ($destinations as $destination => $route) {
            $this->send((string)$destination, $route, $payload);
        }
    }

    private function send(string $destination, mixed $route, array $payload): void {
        if (!is_array($route) || !is_string($route['url'] ?? null)
            || !is_string($route['secret'] ?? null) || preg_match('/^[0-9a-f]{64}$/D', $route['secret']) !== 1) {
            $this->logger->warning('GraviQuest essay event destination has invalid configuration.');
            return;
        }
        $parts = parse_url($route['url']);
        if (!is_array($parts) || ($parts['scheme'] ?? '') !== 'https'
            || empty($parts['host']) || isset($parts['user']) || isset($parts['pass'])) {
            $this->logger->error('GraviQuest essay event endpoint must be an HTTPS URL.');
            return;
        }

        $body = json_encode($payload, JSON_UNESCAPED_SLASHES | JSON_THROW_ON_ERROR);
        $timestamp = (string)time();
        $headers = [
            'Content-Type' => 'application/json',
            'X-Gravitas-Timestamp' => $timestamp,
            'X-Gravitas-Signature' => 'sha256=' . hash_hmac('sha256', $timestamp . '.' . $body, $route['secret']),
            'X-Gravitas-Event-Id' => $payload['event_id'],
        ];

        try {
            $response = $this->clients->newClient()->post($route['url'], [
                'body' => $body, 'headers' => $headers, 'timeout' => 3, 'allow_redirects' => false,
                'http_errors' => false,
            ]);
            $status = $response->getStatusCode();
            if ($status >= 200 && $status < 300) {
                return;
            }
            if (!in_array($status, [408, 425, 429, 500, 502, 503, 504], true)) {
                $this->logger->warning('GraviQuest essay event rejected: project {project}, HTTP {status}', [
                    'app' => self::APP_ID, 'project' => $payload['project_id'], 'status' => $status,
                ]);
                return;
            }
        } catch (\Throwable $error) {
            $this->logger->warning('GraviQuest essay event delivery failed: project {project}, type {type}', [
                'app' => self::APP_ID, 'project' => $payload['project_id'], 'type' => get_class($error),
            ]);
        }

        $this->jobs->scheduleAfter(RetryEssayEventDelivery::class, time() + 5, [
            'project_id' => $payload['project_id'], 'destination' => $destination,
            'payload' => $payload, 'attempt' => 1,
        ]);
    }

    private function uuid(): string {
        $hex = bin2hex(random_bytes(16));
        return substr($hex, 0, 8) . '-' . substr($hex, 8, 4) . '-4'
            . substr($hex, 13, 3) . '-a' . substr($hex, 17, 3) . '-' . substr($hex, 20, 12);
    }
}
