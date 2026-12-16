# frozen_string_literal: true

abort "Wrong Discourse site" unless Discourse.base_url == "https://forum-staging.graviquest.com"
puts "Staging seed step: site-settings"
SiteSetting.title = "GraviQuest Staging Forum"
SiteSetting.disable_emails = "yes"
SiteSetting.allow_index_in_robots_txt = false
SiteSetting.enable_discourse_connect = true
SiteSetting.discourse_connect_url = "https://staging.graviquest.com/api/forum/sso/"
SiteSetting.discourse_connect_csrf_protection = true
SiteSetting.enable_local_logins = false
SiteSetting.enable_local_logins_via_email = false
SiteSetting.enable_local_logins_via_code = false
SiteSetting.enable_signup_cta = false
SiteSetting.force_https = true
SiteSetting.cors_origins = "https://staging.graviquest.com"
SiteSetting.backup_frequency = 0
SiteSetting.max_image_size_kb = 512
SiteSetting.max_attachment_size_kb = 1024
SiteSetting.topic_voting_enabled = true
SiteSetting.post_voting_enabled = true
SiteSetting.approve_unless_allowed_groups = "1|2"
SiteSetting.approve_new_topics_unless_allowed_groups = "1|2"

directory = "/shared/graviquest-stage-integration"
def seed_key(path)
  if File.exist?(path)
    abort "Staging token file does not match an active native key" unless ApiKey.active.with_key(File.read(path).strip).exists?
    return
  end
  ApiKey.transaction do
    key = yield
    key.save!
    File.open(path, File::WRONLY | File::CREAT | File::EXCL, 0600) do |handle|
      handle.write(key.key)
      handle.flush
      handle.fsync
    end
  end
end

puts "Staging seed step: annotation-key"
seed_key("#{directory}/annotation-api-key") do
  ApiKey.new(created_by: Discourse.system_user, description: "GraviQuest staging annotations", scope_mode: :global)
end
puts "Staging seed step: logout-key"
seed_key("#{directory}/logout-api-key") do
  key = ApiKey.new(user: Discourse.system_user, created_by: Discourse.system_user,
                   description: "GraviQuest staging session revocation", scope_mode: :granular)
  key.api_key_scopes.build(resource: "users", action: "show")
  key.api_key_scopes.build(resource: "users", action: "log_out")
  key
end
puts "Staging-specific native keys verified."

puts "Staging seed step: native-webhook"
callback = "https://staging.graviquest.com/api/forum/annotation-webhook/"
unless WebHook.exists?(payload_url: callback)
  names = %w[topic_created topic_revised topic_edited topic_destroyed topic_recovered
             post_created post_edited post_destroyed post_recovered like_created
             reviewable_created reviewable_updated category_updated category_destroyed
             topic_upvote topic_unvote voting_topic_upvote voting_topic_unvote]
  WebHook.create!(
    payload_url: callback,
    content_type: WebHook.content_types["application/json"],
    last_delivery_status: WebHook.last_delivery_statuses[:inactive],
    secret: File.read("#{directory}/webhook-secret").strip,
    verify_certificate: true,
    active: false,
    web_hook_event_types: WebHookEventType.where(name: names),
  )
end
puts "Isolated staging identity and webhook configured for later activation."
