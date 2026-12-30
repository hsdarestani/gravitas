<?php
declare(strict_types=1);

namespace OCA\GravitasCanonical\AppInfo;

use OCA\GravitasCanonical\Listener\EssayFileEventListener;
use OCA\GravitasCanonical\Listener\StudioIdeaNoteEventListener;
use OCP\AppFramework\App;
use OCP\AppFramework\Bootstrap\IBootstrap;
use OCP\AppFramework\Bootstrap\IBootContext;
use OCP\AppFramework\Bootstrap\IRegistrationContext;
use OCP\Files\Events\Node\NodeCopiedEvent;
use OCP\Files\Events\Node\NodeCreatedEvent;
use OCP\Files\Events\Node\NodeDeletedEvent;
use OCP\Files\Events\Node\NodeRenamedEvent;
use OCP\Files\Events\Node\NodeTouchedEvent;
use OCP\Files\Events\Node\NodeWrittenEvent;

class Application extends App implements IBootstrap {
    public const APP_ID = 'gravitascanonical';

    public function __construct(array $urlParams = []) {
        parent::__construct(self::APP_ID, $urlParams);
    }

    public function register(IRegistrationContext $context): void {
        $listener = EssayFileEventListener::class;
        $context->registerEventListener(NodeCreatedEvent::class, $listener);
        $context->registerEventListener(NodeWrittenEvent::class, $listener);
        $context->registerEventListener(NodeTouchedEvent::class, $listener);
        $context->registerEventListener(NodeDeletedEvent::class, $listener);
        $context->registerEventListener(NodeRenamedEvent::class, $listener);
        $context->registerEventListener(NodeCopiedEvent::class, $listener);
        $ideaListener = StudioIdeaNoteEventListener::class;
        $context->registerEventListener(NodeCreatedEvent::class, $ideaListener);
        $context->registerEventListener(NodeWrittenEvent::class, $ideaListener);
        $context->registerEventListener(NodeTouchedEvent::class, $ideaListener);
        $context->registerEventListener(NodeDeletedEvent::class, $ideaListener);
        $context->registerEventListener(NodeRenamedEvent::class, $ideaListener);
        $context->registerEventListener(NodeCopiedEvent::class, $ideaListener);
    }

    public function boot(IBootContext $context): void {
    }
}
