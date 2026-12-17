<?php
declare(strict_types=1);

namespace OCA\GravitasCanonical\BackgroundJob;

use OCP\AppFramework\Utility\ITimeFactory;
use OCP\BackgroundJob\IJobList;
use OCP\BackgroundJob\QueuedJob;
use OCP\Http\Client\IClientService;
use OCP\IConfig;
use Psr\Log\LoggerInterface;

class RetryEssayEventDelivery extends QueuedJob {
    private const APP_ID = 'gravitascanonical';

    public function __construct(
        ITimeFactory $time,
        private IConfig $config,
        private IClientService $clients,
        private IJobList $jobs,
        private LoggerInterface $logger,
    ) {
        parent::__construct($time);
    }

    protected function run($argument): void {
        if (!is_array($argument) || !isset($argument['project_id'], $argument['payload'])) {
            return;
        }
        $projectId = (int)$argument['project_id'];
        $attempt = max(1, (int)($argument['attempt'] ?? 1));
        $routes = json_decode($this->config->getAppValue(self::APP_ID, 'essay_event_routes', '{}'), true);
        $destination = (string)($argument['destination'] ?? 'default');
        $destinations = is_array($routes) ? ($routes[(string)$projectId] ?? []) : [];
        if (!is_array($destinations)) {
            return;
        }
        if (isset($destinations['url'])) {
            $destinations = ['default' => $destinations];
        }
        $route = $destinations[$destination] ?? null;
        if (!is_array($route) || !is_string($route['url'] ?? null)
            || !is_string($route['secret'] ?? null) || preg_match('/^[0-9a-f]{64}$/D', $route['secret']) !== 1) {
            $this->logger->error('GraviQuest essay event retry route missing for project {project}', [
                'app' => self::APP_ID, 'project' => $projectId,
            ]);
            return;
        }

        $parts = parse_url($route['url']);
        if (!is_array($parts) || ($parts['scheme'] ?? '') !== 'https'
            || empty($parts['host']) || isset($parts['user']) || isset($parts['pass'])) {
            $this->logger->error('GraviQuest essay event retry endpoint must be HTTPS.');
            return;
        }

        try {
            $body = json_encode($argument['payload'], JSON_UNESCAPED_SLASHES | JSON_THROW_ON_ERROR);
            $timestamp = (string)time();
            $signature = 'sha256=' . hash_hmac('sha256', $timestamp . '.' . $body, $route['secret']);
            $response = $this->clients->newClient()->post($route['url'], [
                'body' => $body,
                'headers' => [
                    'Content-Type' => 'application/json',
                    'X-Gravitas-Timestamp' => $timestamp,
                    'X-Gravitas-Signature' => $signature,
                    'X-Gravitas-Event-Id' => (string)$argument['payload']['event_id'],
                ],
                'timeout' => 5, 'allow_redirects' => false, 'http_errors' => false,
            ]);
            $status = $response->getStatusCode();
            if ($status >= 200 && $status < 300) {
                return;
            }
            if (!in_array($status, [408, 425, 429, 500, 502, 503, 504], true)) {
                $this->logger->error('GraviQuest essay event retry rejected: HTTP {status}', [
                    'app' => self::APP_ID, 'status' => $status,
                ]);
                return;
            }
        } catch (\Throwable $error) {
            $this->logger->warning('GraviQuest essay event retry failed: {type}', [
                'app' => self::APP_ID, 'type' => get_class($error),
            ]);
        }

        if ($attempt < 10) {
            $delay = min(300, 5 * (2 ** min(6, $attempt - 1)));
            $this->jobs->scheduleAfter(self::class, $this->time->getTime() + $delay, [
                'project_id' => $projectId,
                'destination' => $destination,
                'payload' => $argument['payload'],
                'attempt' => $attempt + 1,
            ]);
        } else {
            $this->logger->error('GraviQuest essay event delivery exhausted durable retries: project {project}', [
                'app' => self::APP_ID, 'project' => $projectId,
            ]);
        }
    }
}
