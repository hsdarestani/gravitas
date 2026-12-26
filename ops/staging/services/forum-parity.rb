# frozen_string_literal: true
# Native Discourse API/ORM parity. Production export runs in a read-only DB
# transaction. Never export users, SSO records, messages, API keys or webhooks.
require "json"
require "fileutils"
require "pathname"

mode = ENV.fetch("GQ_PARITY_MODE")
root = Pathname.new(ENV.fetch("GQ_PARITY_DIR"))
raise "Unsafe working directory" unless root.to_s.match?(%r{\A/tmp/gq-forum-parity-[0-9]+\z})
PROD = "https://forum.graviquest.com"
STAGE = "https://forum-staging.graviquest.com"
WEB = "https://staging.graviquest.com"
SETTINGS = %w[title site_description navigation_menu top_menu desktop_category_page_style
  mobile_category_page_style tagging_enabled poll_enabled always_include_topic_excerpts
  default_locale default_text_size default_homepage topic_list_category_badges
  show_category_definitions_in_top_menu].freeze
GROUP_SETTINGS = %w[approve_unless_allowed_groups approve_new_topics_unless_allowed_groups
  tag_topic_allowed_groups poll_create_allowed_groups].freeze
CATEGORY_FIELDS = %w[name slug color text_color position topic_template default_view
  default_top_period sort_order sort_ascending show_subcategory_list
  subcategory_list_style allow_badges topic_featured_link_allowed].freeze
TOPIC_FIELDS = %w[title slug pinned_at pinned_globally closed archived].freeze
CUSTOM_KEYS = %w[graviquest_content_key graviquest_content_version].freeze
BRAND_FIELDS = %w[logo logo_dark large_icon favicon mobile_logo mobile_logo_dark logo_small logo_small_dark].freeze

def group_names(value)
  value.to_s.split("|").reject(&:empty?).map { |id| Group.find(Integer(id)).name }
end

def read_setting(key)
  SiteSetting.public_send(key) if SiteSetting.respond_to?(key)
end

def rewrite_web(text)
  text.to_s.gsub(%r{https://forum\.graviquest\.com(?=[/:?#]|\z)}, STAGE)
    .gsub(%r{https://graviquest\.com(?=[/:?#]|\z)}, WEB)
end

def assert_source_text(text)
  # Native Discourse upload locators cannot be resolved in another DB. Stop
  # rather than insert broken/private links or import signed annotation tags.
  raise "Public content contains a native upload requiring explicit asset mapping" if text.to_s.match?(%r{upload://|/uploads/short-url/})
  raise "Production annotation marker cannot be copied to staging" if text.to_s.match?(/graviquest-annotation|gq-annotation|gq_website_annotation/i)
end

def category_acl(category)
  rows = category.category_groups.includes(:group).map { |r| [r.group.name, r.permission_type] }.to_h
  rows = {"everyone" => CategoryGroup.permission_types[:full]} if rows.empty? && !category.read_restricted
  raise "Restricted category has no ACL" if rows.empty?
  rows
end

def theme_scheme(scheme)
  return nil unless scheme
  {"name" => scheme.name, "colors" => scheme.color_scheme_colors.pluck(:name, :hex).to_h}
end

# The storage key can be randomized, and built-in images use synthetic
# digests. Only emit a public locator and a separately sourced byte identity.
def public_brand(key, value)
  return if value.nil? || value == ""
  upload = value if value.is_a?(Upload)
  if value.is_a?(String)
    raise "Unsafe branding locator: #{key}" if value.match?(/[?#\\[:space:][:cntrl:]]/)
    variants = [value]
    if value.match?(%r{\A(?:https:)?//})
      path = value.delete_prefix("https:")
      variants = [path, "https:#{path}"]
    end
    matches = Upload.where(url: variants).limit(2).to_a
    raise "Ambiguous branding upload: #{key}" if matches.size > 1
    upload = matches.first
  end
  raise "Non-public branding upload: #{key}" if upload && upload.secure != false
  locator = upload ? upload.url.to_s : value
  return {"unresolved" => "missing_locator"} unless locator.is_a?(String) && !locator.empty?
  unless locator.match?(%r{\A(?:(?:https:)?//[a-zA-Z0-9.-]+)?/(?!/)[A-Za-z0-9_./-]+\z}) &&
         !locator.split("/").intersect?(%w[. ..])
    raise "Unsafe branding locator: #{key}"
  end
  # Only the native configured upload prefix may be mapped to the approved
  # path-style CDN. Never dereference a storage URL or call signed_url_for_path.
  if upload && locator.start_with?("//", "https://") && SiteSetting.enable_s3_uploads
    base = Discourse.store.absolute_base_url.to_s.delete_prefix("https:").delete_suffix("/")
    if !base.empty? && locator.delete_prefix("https:").start_with?("#{base}/")
      locator = Discourse.store.cdn_url(locator.delete_prefix("https:"))
    end
  end
  locator = "https:#{locator}" if locator.start_with?("//")
  locator = "https://graviquest.com#{locator}" if locator.start_with?("/graviquest-uploads/")
  locator = "#{PROD}#{locator}" if locator.start_with?("/")
  kind = case locator
         when %r{\Ahttps://forum\.graviquest\.com/images/[A-Za-z0-9_-]+\.[A-Za-z0-9]+\z} then "seed"
         when %r{\Ahttps://forum\.graviquest\.com/uploads/default/original/} then "local"
         when %r{\Ahttps://graviquest\.com/graviquest-uploads/original/} then "proxy"
         else raise "Unapproved branding route: #{key}"
         end
  original = upload&.original_sha1.to_s
  digest = original.empty? ? upload&.sha1.to_s : original
  content_sha1 = digest if kind != "seed" && digest.match?(/\A[0-9a-f]{40}\z/)
  puts "branding field=#{key} route=#{kind} native=#{!!upload} original_digest=#{!original.empty?} content_digest=#{!!content_sha1}"
  {"url" => locator, "content_sha1" => content_sha1}
end

if mode == "export"
  raise "Not production forum" unless Discourse.base_url == PROD
  raise "Export directory must be empty" unless root.directory? && root.children.empty?
  ActiveRecord::Base.transaction do
    ActiveRecord::Base.connection.execute("SET TRANSACTION READ ONLY")
    theme = Theme.find(SiteSetting.default_theme_id)
    raise "Unexpected live default theme" unless theme.name == "GraviQuest Community"
    raise "Theme components need explicit mapping" if theme.respond_to?(:child_themes) && theme.child_themes.any?
    ThemeStore::ZipExporter.new(theme).with_export_dir do |directory|
      FileUtils.cp_r(directory, root.join("theme"))
    end
    categories = Category.where(read_restricted: false).order(:id).filter_map do |c|
      public_room = !c.read_restricted && Guardian.new(nil).can_see?(c)
      next unless public_room
      description = c.topic&.first_post
      about = description && !description.hidden && !description.deleted_at && Guardian.new(nil).can_see?(description) ? description.raw.to_s : ""
      assert_source_text(about)
      fields = c.attributes.slice(*CATEGORY_FIELDS)
      fields.merge("id" => c.id, "parent_id" => c.parent_category_id,
        "definition_topic_id" => c.topic_id,
        "permissions" => category_acl(c),
        "restricted" => c.read_restricted, "about" => about,
        "public" => public_room, "enable_topic_voting" => c.custom_fields["enable_topic_voting"] == true)
    end
    definitions = Category.where.not(topic_id: nil).pluck(:topic_id)
    public_ids = categories.select { |c| c["public"] }.map { |c| c["id"] }
    topics = Topic.where(category_id: public_ids, archetype: "regular", visible: true, deleted_at: nil)
      .where.not(id: definitions).order(:id).filter_map do |topic|
      next unless Guardian.new(nil).can_see?(topic)
      opening = topic.first_post
      next unless opening && !opening.deleted_at && !opening.hidden && Guardian.new(nil).can_see?(opening)
      raw = opening.raw
      assert_source_text(raw)
      fields = topic.attributes.slice(*TOPIC_FIELDS)
      fields.merge("id" => topic.id, "category_id" => topic.category_id, "raw" => raw,
        "tags" => topic.tags.visible(Guardian.new(nil)).pluck(:name), "custom" => topic.custom_fields.slice(*CUSTOM_KEYS),
        "created_at" => topic.created_at.iso8601, "last_posted_at" => topic.last_posted_at&.iso8601)
    end
    settings = SETTINGS.to_h { |key| [key, read_setting(key)] }.compact
    groups = GROUP_SETTINGS.filter_map { |key| [key, group_names(read_setting(key))] if SiteSetting.respond_to?(key) }.to_h
    nav = SiteSetting.default_navigation_menu_categories.to_s.split("|").filter_map { |x| Integer(x, exception: false) }
    nav &= public_ids
    schemes = {"default" => theme_scheme(theme.color_scheme),
               "dark" => theme_scheme(ColorScheme.find_by(id: read_setting("default_dark_mode_color_scheme_id")))}
    theme_topics = %w[next_topic_poll_id open_question_topic_id].to_h do |name|
      [name, theme.respond_to?(:get_setting) ? theme.get_setting(name).to_s.to_i : 0]
    end
    # Export branding only through public uploaded files; do not read bucket
    # configuration or signed/private URLs. The tracked logo is a fallback.
    branding = BRAND_FIELDS.to_h do |key|
      [key, public_brand(key, read_setting(key))]
    end.compact
    # Keep an explicit reference policy for every native numeric target. This
    # lets import distinguish an eligible public target from private, deleted
    # or otherwise unavailable content without copying private data.
    eligible_topic_ids = topics.map { |row| row["id"] }
    definition_topic_ids = categories.filter_map do |row|
      row["definition_topic_id"] if row["public"] && row["definition_topic_id"]
    end
    topic_policy = Topic.pluck(:id).to_h do |id|
      [id.to_s, (eligible_topic_ids.include?(id) || definition_topic_ids.include?(id)) ? "eligible" : "excluded"]
    end
    category_policy = Category.pluck(:id).to_h do |id|
      [id.to_s, public_ids.include?(id) ? "eligible" : "excluded"]
    end
    data = {"categories" => categories, "topics" => topics, "settings" => settings,
      "group_settings" => groups, "navigation" => nav, "schemes" => schemes,
      "theme_topics" => theme_topics, "branding" => branding,
      "reference_policy" => {"t" => topic_policy, "c" => category_policy}}
    File.write(root.join("manifest.json"), JSON.pretty_generate(data))
    puts "Readonly native export: #{categories.size} categories / #{topics.size} public opening posts."
  end
  exit
end

raise "Not isolated staging forum" unless mode == "import" && Discourse.base_url == STAGE
raise "Staging email isolation missing" unless SiteSetting.disable_emails.to_s == "yes"
raise "Staging Connect configuration invalid" unless SiteSetting.enable_discourse_connect &&
  SiteSetting.discourse_connect_url == "#{WEB}/api/forum/sso/" &&
  !SiteSetting.enable_local_logins && !SiteSetting.enable_local_logins_via_email &&
  !SiteSetting.enable_local_logins_via_code
data = JSON.parse(root.join("manifest.json").read)
existing_links = JSON.parse(root.join("stage-links.json").read)
user = Discourse.system_user
categories, topics, links = {}, {}, []
reference_issues = []
topic_specs = data.fetch("topics")
category_specs = data.fetch("categories")
raise "Source taxonomy incomplete" if category_specs.empty? || topic_specs.empty?

# Do not import a private user or membership. Create only empty named custom
# groups required by ACLs. Existing stage group membership is never changed.
def ensure_group(name)
  return Group.find_by!(name: name) if Group.exists?(name: name)
  raise "Unexpected automatic group not provisioned" if %w[everyone admins moderators staff trust_level_0 trust_level_1 trust_level_2 trust_level_3 trust_level_4].include?(name)
  Group.create!(name: name, visibility_level: Group.visibility_levels[:members],
                members_visibility_level: Group.visibility_levels[:members])
end

# Reconcile parent/slug (never production numeric IDs). Preserve any extra
# stage categories, including registered annotation categories and history.
ActiveRecord::Base.transaction do
  pending = category_specs.dup
  until pending.empty?
    ready = pending.select { |row| row["parent_id"].nil? || categories.key?(row["parent_id"]) }
    raise "Unresolved category hierarchy" if ready.empty?
    ready.each do |row|
      parent = categories[row["parent_id"]]
      permissions = row.fetch("permissions")
      permissions.each_key { |name| ensure_group(name) }
      candidates = Category.where(slug: row.fetch("slug"), parent_category_id: parent&.id).to_a
      raise "Ambiguous category slug" if candidates.size > 1
      category = candidates.first
      fields = row.slice(*CATEGORY_FIELDS).select { |key, _| Category.column_names.include?(key) }
      fields["topic_template"] = rewrite_web(fields["topic_template"]) if fields.key?("topic_template")
      if category
        restricted, expected = Category.resolve_permissions(permissions)
        raise "Existing staging category ACL differs; preserve it for review: #{row.fetch('slug')}" unless category.read_restricted == restricted &&
          category.category_groups.pluck(:group_id, :permission_type).sort == expected.sort
        category.update!(fields)
      else
        category = Category.create!(fields.merge("parent_category" => parent, "user" => user, "permissions" => permissions))
      end
      if row["enable_topic_voting"] && defined?(DiscourseTopicVoting::ENABLE_TOPIC_VOTING_SETTING)
        category.custom_fields[DiscourseTopicVoting::ENABLE_TOPIC_VOTING_SETTING] = true
        category.save_custom_fields
      end
      categories[row.fetch("id")] = category
      pending.delete(row)
    end
  end
  # Category definition topics are created by Category itself and were
  # intentionally excluded from the regular topic export. They still need a
  # source-to-local mapping so links such as /t/9 can be rewritten safely.
  category_specs.each do |row|
    source_id = row["definition_topic_id"]
    category = categories.fetch(row.fetch("id"))
    # Category definition topics are public through their category even when
    # the native Topic visibility flag is stale during recovery. Resolve them
    # by the local category topic identity before any link rewrite.
    next unless source_id && category.topic
    topics[source_id] = category.topic
  end
  # First create/find every opening post; then rewrite internal numeric links.
  # Native markers are stored solely on staging; existing content-key links
  # are authoritative and an ambiguous match aborts the transaction.
  topic_specs.each do |row|
    category = categories.fetch(row.fetch("category_id"))
    key = row.fetch("custom")["graviquest_content_key"]
    candidates = TopicCustomField.where(name: "gq_stage_parity_origin_id", value: row.fetch("id").to_s).pluck(:topic_id)
    candidates += TopicCustomField.where(name: "graviquest_content_key", value: key).pluck(:topic_id) if key.present?
    local_link = key.present? ? existing_links.find { |link| link["content_key"] == key } : nil
    if local_link
      linked = Topic.find_by(id: local_link.fetch("discourse_topic_id"))
      if linked && linked.title == row.fetch("title") && linked.category_id == category.id
        candidates << linked.id
      end
    end
    candidates += Topic.where(category_id: category.id, slug: row.fetch("slug"), title: row.fetch("title"),
                              archetype: "regular").pluck(:id)
    candidates = candidates.uniq
    raise "Conflicting existing forum discussion mapping" if candidates.size > 1
    if candidates.present?
      topic = Topic.find(candidates.first)
      raise "Existing topic is not public or category differs" unless topic.visible && topic.archetype == "regular" && topic.category_id == category.id
    else
      tags = row.fetch("tags")
      tags.each { |tag| Tag.find_or_create_by!(name: tag) }
      post = PostCreator.create!(user, title: row.fetch("title"), raw: rewrite_web(row.fetch("raw")),
        category: category.id, tags: tags, skip_validations: true)
      raise "Native creation failed" unless post.persisted? && post.topic
      topic = post.topic
      topic.update!(created_at: row.fetch("created_at"), slug: row.fetch("slug"))
    end
    raise "Mapped annotation cannot be overwritten by parity" if (topic.respond_to?(:external_id) && topic.external_id.to_s.start_with?("gq-annotation")) ||
      existing_links.any? { |link| link["annotation_root"] && link["discourse_topic_id"] == topic.id }
    TopicCustomField.find_or_create_by!(topic_id: topic.id, name: "gq_stage_parity_origin_id", value: row.fetch("id").to_s)
    row.fetch("custom").each do |name, value|
      next unless CUSTOM_KEYS.include?(name) && value.present?
      field = TopicCustomField.find_or_initialize_by(topic_id: topic.id, name: name)
      raise "Existing custom mapping differs" if field.persisted? && field.value != value
      field.update!(value: value)
    end
    topics[row.fetch("id")] = topic
    links << {"content_key" => key, "discourse_topic_id" => topic.id, "discourse_category_id" => category.id,
              "content_version" => row.fetch("custom")["graviquest_content_version"].to_s} if key.present?
  end

  # Topic and category numbers belong to their own Discourse database.
  # Keep a canonical slug and ID on Staging, including the rest of the URL
  # (such as a topic post number or a category sort parameter).
  remap = lambda do |raw|
    rewritten = rewrite_web(raw)
    rewritten.gsub(%r{(?<![[:alnum:]/._-])(?:https://forum-staging\.graviquest\.com)?/(t|c)/(?:[[:alpha:]%][^/\s)\]"'<>?#]*/)*(\d+)(?=[/\s)\]"'<>?#]|\z)}) do
      kind = Regexp.last_match(1)
      original = Regexp.last_match(2).to_i
      match = (kind == "t" ? topics : categories)[original]
      unless match
        # A hard-deleted or otherwise unavailable production object has no
        # row from which the exporter can build a policy entry. Treat that
        # absence explicitly as unavailable and record it below. An eligible
        # source object still has an `eligible` policy and continues to fail
        # loudly if its staging mapping is missing.
        state = data.dig("reference_policy", kind, original.to_s) || "unavailable"
        unless %w[excluded unavailable].include?(state)
          raise "Unmapped native forum link #{kind}/#{original}"
        end
        reference_issues << {"kind" => kind, "source_id" => original, "reason" => state}
        # Preserve readable content while ensuring the imported document never
        # points to Production or to a missing Staging object.
        next STAGE + "/"
      end
      slugs = kind == "c" && match.parent_category ? "#{match.parent_category.slug}/#{match.slug}" : match.slug
      "#{STAGE}/#{kind}/#{slugs}/#{match.id}"
    end
  end
  category_specs.each do |row|
    category = categories.fetch(row.fetch("id"))
    next unless row["public"] && row["about"].present?
    about = remap.call(row["about"])
    post = category.topic&.first_post
    if post && post.raw != about
      PostRevisor.new(post).revise!(user, {raw: about}, skip_validations: true, bypass_bump: true)
    end
  end
  topic_specs.each do |row|
    topic = topics.fetch(row.fetch("id"))
    raw = remap.call(row.fetch("raw"))
    post = topic.first_post
    # Only update imported official openings. Never edit a native member's
    # unrelated staging post merely because it has the same title.
    if post.raw != raw || topic.title != row.fetch("title")
      raise "Existing member-authored topic differs" unless post.user_id == user.id
      PostRevisor.new(post, topic).revise!(user, {raw: raw, title: row.fetch("title")}, skip_validations: true, bypass_bump: true)
    end
    changes = row.slice("pinned_at", "pinned_globally", "closed", "archived")
    # Keep the original stage activity if replies exist.
    changes["last_posted_at"] = row["last_posted_at"] if topic.posts_count == 1 && row["last_posted_at"]
    topic.update!(changes)
    raise "Native public topic verification failed" unless Guardian.new(nil).can_see?(topic.reload)
  end

  # Unlist the precise empty default staging installation placeholder;
  # preserve the post, ID and history. Never unlist a legitimate stage thread.
  placeholder = Topic.find_by(id: 5, slug: "welcome-to-graviquest-staging-forum")
  if placeholder && placeholder.posts_count == 1 && placeholder.first_post&.user_id == user.id &&
     !topics.values.any? { |t| t.id == placeholder.id } &&
     !existing_links.any? { |link| link["discourse_topic_id"] == placeholder.id }
    placeholder.update!(visible: false)
  end

  data.fetch("settings").each do |key,value|
    raise "Unexpected site setting" unless SETTINGS.include?(key)
    SiteSetting.public_send("#{key}=",value) if SiteSetting.respond_to?("#{key}=")
  end
  data.fetch("group_settings").each do |key,names|
    raise "Unexpected group setting" unless GROUP_SETTINGS.include?(key)
    ids = names.map { |name| ensure_group(name).id }.join("|")
    SiteSetting.public_send("#{key}=",ids)
  end
  SiteSetting.default_navigation_menu_categories = data.fetch("navigation").map { |id| categories.fetch(id).id }.join("|")
  SiteSetting.logout_redirect = "#{WEB}/api/forum/signed-out/"
  SiteSetting.cors_origins = WEB
  SiteSetting.discourse_connect_csrf_protection = true
  SiteSetting.discourse_connect_overrides_avatar = true
  SiteSetting.auth_overrides_name = true
  SiteSetting.allow_index_in_robots_txt = false
  # Theme source was exported by the native exporter. All public website links
  # are rewritten in text files before importing; the native compiler is the
  # same path used by the existing Production theme release.
  path = root.join("theme")
  raise "Unexpected exported theme" unless JSON.parse(path.join("about.json").read)["name"] == "GraviQuest Community"
  Dir.glob("#{path}/**/*", File::FNM_DOTMATCH).each do |file|
    next unless File.file?(file) && file.match?(/\.(?:json|yml|yaml|js|gjs|hbs|html|scss|css|svg)$/)
    source = File.read(file)
    revised = remap.call(source)
    # The visitor Saved control is computed by account-tools.gjs at runtime.
    # Pin the website host in the isolated staging theme even when an older
    # Discourse theme cache retains the pre-rewrite module. Production keeps
    # its own theme unchanged, while every staging account-tool URL stays on
    # the staging website.
    if file.end_with?("/account-tools.gjs")
      revised = revised.gsub(%r{^const SITE = .*;$}, 'const SITE = "https://staging.graviquest.com";')
      revised = revised.gsub("https://graviquest.com", WEB)
    end
    File.write(file,revised) if revised != source
  end
  scheme_ids = {}
  data.fetch("schemes").each do |kind, value|
    next unless value && value["colors"].present?
    name = "GraviQuest staging #{kind}"
    scheme = ColorScheme.find_by(name: name) || ColorScheme.create_from_base(name: name, base_scheme_id: -2, colors: value["colors"])
    value["colors"].each do |n,h|
      color = scheme.color_scheme_colors.find_by(name: n)
      color.update!(hex: h) if color
    end
    scheme.clear_colors_cache
    scheme.save!
    scheme_ids[kind] = scheme.id
  end
  theme = RemoteTheme.import_theme_from_directory(path.to_s, theme_id: Theme.find_by(name: "GraviQuest Community")&.id)
  raise "Native theme import failed" unless theme.persisted? && theme.errors.empty?
  theme.update!(color_scheme_id: scheme_ids.fetch("default"), user_selectable: true)
  data.fetch("theme_topics").each { |key,id| theme.update_setting(key, topics[id]&.id || 0) }
  theme.update_javascript_cache!
  compiled = theme.javascript_cache&.content.to_s
  raise "Theme JavaScript compilation failed" if compiled.blank? || compiled.start_with?("throw new Error(")
  theme.theme_fields.each(&:ensure_baked!)
  raise "Theme field compilation failed" if theme.theme_fields.where.not(error: [nil, ""]).exists?
  %i[common_theme desktop_theme mobile_theme].each { |target| Stylesheet::Manager.new(theme_id: theme.id).stylesheet_data(target) }
  SiteSetting.default_theme_id = theme.id
  if scheme_ids["dark"] && SiteSetting.respond_to?(:default_dark_mode_color_scheme_id=)
    SiteSetting.default_dark_mode_color_scheme_id = scheme_ids["dark"]
  end
  # Native public branding assets are copied without Production credentials.
  # A tracked brand logo is used only if the native setting is absent.
  BRAND_FIELDS.each do |key|
    file = Dir.glob(root.join("brand", "#{key}.*").to_s).first
    file ||= root.join("brand", "Logotype_White.svg").to_s if %w[logo mobile_logo].include?(key) && !data.fetch("branding").key?(key)
    next unless file && File.file?(file) && SiteSetting.respond_to?("#{key}=")
    current = read_setting(key)
    if current.is_a?(Upload) && current.secure == false
      next if current.url == data.dig("branding", key, "url")&.delete_prefix(PROD) && current.url.start_with?("/images/")
    end
    upload = File.open(file, "rb") { |io| UploadCreator.new(io, File.basename(file), type: "branding").create_for(user.id) }
    unless upload.persisted?
      warn "branding field=#{key} unresolved=native_import"
      next
    end
    raise "Non-public staging brand: #{key}" unless upload.secure == false
    SiteSetting.public_send("#{key}=", upload.id)
  end
  raise "Stage native email isolation changed" unless SiteSetting.disable_emails.to_s == "yes"
  File.write(root.join("links.json"), JSON.pretty_generate(links: links, topic_ids: topics.transform_values(&:id), category_ids: categories.transform_values(&:id)))
  puts "Staging native import: #{categories.size} categories / #{topics.size} public opening posts / #{links.size} discussion keys."
end
unless reference_issues.empty?
  unique = reference_issues.uniq { |issue| [issue["kind"], issue["source_id"], issue["reason"]] }
  File.write(root.join("reference-issues.json"), JSON.pretty_generate(unique))
  puts "Neutralized #{unique.size} excluded or unavailable native forum references."
end
