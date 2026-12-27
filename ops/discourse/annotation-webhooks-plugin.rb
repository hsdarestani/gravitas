# frozen_string_literal: true

# name: graviquest-annotation-webhooks
# about: Emits the native like-removal event to the paired GraviQuest annotation receiver.
# version: 1.0.0

after_initialize do
  on(:like_destroyed) do |like, _destroyer|
    paired_origins = {
      "https://forum-staging.graviquest.com" => "https://staging.graviquest.com",
      "https://forum.graviquest.com" => "https://graviquest.com",
    }
    origin = paired_origins[Discourse.base_url]
    next if origin.nil?
    post = like.post
    topic = post&.topic
    next if topic.nil? || !topic.regular?
    callback = "#{origin}/api/forum/annotation-webhook/"
    hook = WebHook.find_by(payload_url: callback, active: true, verify_certificate: true)
    next if hook.nil?
    payload = WebHook.generate_payload(:like, like, WebHookLikeSerializer)
    Jobs.enqueue(
      :emit_web_hook_event,
      web_hook_id: hook.id,
      event_name: "like_destroyed",
      event_type: "like",
      id: post.id,
      category_id: topic.category_id,
      payload: payload,
    )
  end
end
