CREATE TABLE public.activity_log (
    id integer NOT NULL,
    ts text NOT NULL,
    kind text NOT NULL,
    level text DEFAULT 'info'::text NOT NULL,
    message text NOT NULL,
    product_id integer,
    meta jsonb
);
CREATE SEQUENCE public.activity_log_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
ALTER SEQUENCE public.activity_log_id_seq OWNED BY public.activity_log.id;
CREATE TABLE public.admin_users (
    id integer NOT NULL,
    email text NOT NULL,
    password_hash text NOT NULL,
    created_at text
);
CREATE SEQUENCE public.admin_users_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
ALTER SEQUENCE public.admin_users_id_seq OWNED BY public.admin_users.id;
CREATE TABLE public.ai_recommendations (
    id integer NOT NULL,
    generated_at text NOT NULL,
    analysis_type text NOT NULL,
    headline text NOT NULL,
    payload jsonb NOT NULL,
    applied integer DEFAULT 0,
    dismissed integer DEFAULT 0
);
CREATE SEQUENCE public.ai_recommendations_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
ALTER SEQUENCE public.ai_recommendations_id_seq OWNED BY public.ai_recommendations.id;
CREATE TABLE public.brand_keywords (
    id integer NOT NULL,
    brand_id integer NOT NULL,
    keyword text NOT NULL,
    source text DEFAULT 'manual'::text,
    status text DEFAULT 'active'::text,
    created_at text,
    last_scanned_at text,
    scans integer DEFAULT 0
);
CREATE SEQUENCE public.brand_keywords_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
ALTER SEQUENCE public.brand_keywords_id_seq OWNED BY public.brand_keywords.id;
CREATE TABLE public.brands (
    id integer NOT NULL,
    name text NOT NULL,
    slug text,
    active integer DEFAULT 1,
    niche text DEFAULT ''::text,
    target_audience text DEFAULT ''::text,
    example_products text DEFAULT ''::text,
    sell_price_min double precision DEFAULT 40,
    sell_price_max double precision DEFAULT 119,
    auto_keywords_enabled integer DEFAULT 1,
    keywords_per_scan integer DEFAULT 6,
    last_keywords_generated_at text,
    created_at text
);
CREATE SEQUENCE public.brands_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
ALTER SEQUENCE public.brands_id_seq OWNED BY public.brands.id;
CREATE TABLE public.comment_reply_log (
    id integer NOT NULL,
    comment_id text,
    reply_type text DEFAULT 'comment'::text,
    replied_at text,
    matched_rule text
);
CREATE SEQUENCE public.comment_reply_log_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
ALTER SEQUENCE public.comment_reply_log_id_seq OWNED BY public.comment_reply_log.id;
CREATE TABLE public.enrichment_log (
    id integer NOT NULL,
    ts text NOT NULL,
    flag_on integer DEFAULT 0 NOT NULL,
    snippet_injected integer DEFAULT 0 NOT NULL,
    snippet_length integer DEFAULT 0 NOT NULL,
    skip_reason text,
    batch_size integer DEFAULT 0 NOT NULL,
    accepted_count integer DEFAULT 0 NOT NULL,
    rejected_count integer DEFAULT 0 NOT NULL,
    avg_score double precision
);
CREATE SEQUENCE public.enrichment_log_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
ALTER SEQUENCE public.enrichment_log_id_seq OWNED BY public.enrichment_log.id;
CREATE TABLE public.inbox_messages (
    id integer NOT NULL,
    external_id text,
    kind text NOT NULL,
    sender_id text,
    sender_name text,
    text text,
    media_id text,
    is_lead integer DEFAULT 0,
    auto_reply text,
    handled integer DEFAULT 0,
    received_at text NOT NULL
);
CREATE SEQUENCE public.inbox_messages_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
ALTER SEQUENCE public.inbox_messages_id_seq OWNED BY public.inbox_messages.id;
CREATE TABLE public.jobs (
    id integer NOT NULL,
    keywords_json text,
    status text,
    progress integer DEFAULT 0,
    scraped integer DEFAULT 0,
    after_basic integer DEFAULT 0,
    after_profit integer DEFAULT 0,
    after_dedup integer DEFAULT 0,
    after_ai integer DEFAULT 0,
    created_at text,
    brand_id integer
);
CREATE SEQUENCE public.jobs_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
ALTER SEQUENCE public.jobs_id_seq OWNED BY public.jobs.id;
CREATE TABLE public.pipeline_products (
    id integer NOT NULL,
    job_id integer,
    source_id text,
    title text,
    product_name text DEFAULT ''::text,
    image_url text,
    url text DEFAULT ''::text,
    price_cny double precision DEFAULT 0,
    cost_eur double precision DEFAULT 0,
    sell_price_eur double precision DEFAULT 0,
    orders integer DEFAULT 0,
    rating double precision DEFAULT 0,
    margin_pct double precision DEFAULT 0,
    raw_score double precision DEFAULT 0,
    filter_stage text,
    filter_reason text DEFAULT ''::text,
    ai_score double precision DEFAULT 0,
    ai_niche_fit double precision DEFAULT 0,
    ai_visual double precision DEFAULT 0,
    trend_score double precision DEFAULT 0,
    competition_score double precision DEFAULT 0,
    ai_provider text DEFAULT ''::text,
    created_at text
);
CREATE SEQUENCE public.pipeline_products_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
ALTER SEQUENCE public.pipeline_products_id_seq OWNED BY public.pipeline_products.id;
CREATE TABLE public.post_log (
    id integer NOT NULL,
    product_id integer,
    posted_at text
);
CREATE SEQUENCE public.post_log_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
ALTER SEQUENCE public.post_log_id_seq OWNED BY public.post_log.id;
CREATE TABLE public.products (
    id integer NOT NULL,
    job_id integer,
    source text,
    source_id text,
    title text,
    title_translated text,
    product_name text,
    price_cny double precision,
    cost_eur double precision,
    sell_price_eur double precision,
    margin_pct double precision,
    orders integer,
    rating double precision,
    images_json text,
    url text,
    category text,
    keyword text,
    score double precision,
    niche_fit double precision,
    visual_appeal double precision,
    trend_score double precision,
    competition_score double precision DEFAULT 0,
    caption text,
    description text DEFAULT ''::text,
    hashtags_json text,
    ai_provider text DEFAULT ''::text,
    has_chinese_text integer DEFAULT 0,
    chinese_text_note text DEFAULT ''::text,
    stage text DEFAULT 'SCRAPED'::text,
    rejection_reason text,
    review_note text,
    approved_at text,
    rejected_at text,
    posted_at text,
    created_at text,
    audience text DEFAULT ''::text,
    instagram_url text DEFAULT ''::text,
    composite_score double precision DEFAULT 0,
    verdict text DEFAULT ''::text,
    product_tier text DEFAULT ''::text,
    confidence double precision DEFAULT 0,
    viral_angle text DEFAULT ''::text,
    emotional_hook text DEFAULT ''::text,
    cute_appeal double precision DEFAULT 0,
    giftability double precision DEFAULT 0,
    scores_json text DEFAULT ''::text,
    brand_id integer
);
CREATE SEQUENCE public.products_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
ALTER SEQUENCE public.products_id_seq OWNED BY public.products.id;
CREATE TABLE public.products_raw (
    id integer NOT NULL,
    job_id integer,
    source text,
    source_id text,
    product_name text,
    price double precision,
    image_url text,
    merchant text,
    raw_data text,
    created_at text
);
CREATE SEQUENCE public.products_raw_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
ALTER SEQUENCE public.products_raw_id_seq OWNED BY public.products_raw.id;
CREATE TABLE public.settings (
    key text NOT NULL,
    value text
);
ALTER TABLE ONLY public.activity_log ALTER COLUMN id SET DEFAULT nextval('public.activity_log_id_seq'::regclass);
ALTER TABLE ONLY public.admin_users ALTER COLUMN id SET DEFAULT nextval('public.admin_users_id_seq'::regclass);
ALTER TABLE ONLY public.ai_recommendations ALTER COLUMN id SET DEFAULT nextval('public.ai_recommendations_id_seq'::regclass);
ALTER TABLE ONLY public.brand_keywords ALTER COLUMN id SET DEFAULT nextval('public.brand_keywords_id_seq'::regclass);
ALTER TABLE ONLY public.brands ALTER COLUMN id SET DEFAULT nextval('public.brands_id_seq'::regclass);
ALTER TABLE ONLY public.comment_reply_log ALTER COLUMN id SET DEFAULT nextval('public.comment_reply_log_id_seq'::regclass);
ALTER TABLE ONLY public.enrichment_log ALTER COLUMN id SET DEFAULT nextval('public.enrichment_log_id_seq'::regclass);
ALTER TABLE ONLY public.inbox_messages ALTER COLUMN id SET DEFAULT nextval('public.inbox_messages_id_seq'::regclass);
ALTER TABLE ONLY public.jobs ALTER COLUMN id SET DEFAULT nextval('public.jobs_id_seq'::regclass);
ALTER TABLE ONLY public.pipeline_products ALTER COLUMN id SET DEFAULT nextval('public.pipeline_products_id_seq'::regclass);
ALTER TABLE ONLY public.post_log ALTER COLUMN id SET DEFAULT nextval('public.post_log_id_seq'::regclass);
ALTER TABLE ONLY public.products ALTER COLUMN id SET DEFAULT nextval('public.products_id_seq'::regclass);
ALTER TABLE ONLY public.products_raw ALTER COLUMN id SET DEFAULT nextval('public.products_raw_id_seq'::regclass);
INSERT INTO public.activity_log VALUES (1, '2026-12-25T11:04:57.071661+00:00', 'posted', 'info', 'Posted', NULL, '{}');
INSERT INTO public.admin_users VALUES (1, 'owner@old.test', '$2b$04$abcdefghijklmnopqrstuuKj1Yt3mJ3m3mJ3m3mJ3m3mJ3m3mJ3m2', '2026-12-25T11:04:57.063317+00:00');
INSERT INTO public.brand_keywords VALUES (1, 1, 'couple gifts', 'manual', 'active', '2026-12-25T11:04:57.059771+00:00', NULL, 0);
INSERT INTO public.brand_keywords VALUES (2, 1, 'romantic gifts for her', 'manual', 'active', '2026-12-25T11:04:57.060645+00:00', NULL, 0);
INSERT INTO public.brand_keywords VALUES (3, 1, 'gifts for boyfriend', 'manual', 'active', '2026-12-25T11:04:57.061038+00:00', NULL, 0);
INSERT INTO public.brand_keywords VALUES (4, 1, 'gifts for girlfriend', 'manual', 'active', '2026-12-25T11:04:57.061304+00:00', NULL, 0);
INSERT INTO public.brand_keywords VALUES (5, 1, 'anniversary gifts', 'manual', 'active', '2026-12-25T11:04:57.061533+00:00', NULL, 0);
INSERT INTO public.brands VALUES (1, 'Tskvili', 'default', 1, 'couple gifts & romantic products', 'couples and people buying gifts for partners, ages 18-35', 'matching couple bracelets, personalised photo frames, couple card games, romantic candle sets, love letter boxes, matching phone cases', 15, 80, 1, 6, NULL, '2026-12-25T11:04:57.058931+00:00');
INSERT INTO public.brands VALUES (2, 'Tskvili', 'tskvili-96697', 1, '', '', '', 40, 119, 1, 6, NULL, '2026-12-25T11:04:57.068692+00:00');
INSERT INTO public.brands VALUES (3, 'tskvili', 'tskvili-2', 1, '', '', '', 40, 119, 1, 6, NULL, '2026-01-01T00:00:00+00:00');
INSERT INTO public.comment_reply_log VALUES (1, '9', 'comment', '2026-12-25T11:04:57.071180+00:00', 'price');
INSERT INTO public.inbox_messages VALUES (1, 'm:1', 'dm', 'cust-1', '', 'is it still available', '', 1, '', 0, '2026-12-25T11:04:57.069870+00:00');
INSERT INTO public.inbox_messages VALUES (2, 'm:2', 'dm', 'cust-1', '', 'hello?', '', 0, '', 0, '2026-12-25T11:04:57.070483+00:00');
INSERT INTO public.inbox_messages VALUES (3, 'c:9', 'comment', 'cust-2', 'gio', 'price?', '', 0, '', 0, '2026-12-25T11:04:57.070834+00:00');
INSERT INTO public.jobs VALUES (1, '["lamp"]', 'queued', 0, 0, 0, 0, 0, 0, '2026-12-25T11:04:57.066855+00:00', 1);
INSERT INTO public.post_log VALUES (1, 1, '2026-12-25T11:04:57.072224+00:00');
INSERT INTO public.products VALUES (1, 1, '', '1688_1', 'Lamp', '', '', 0, 0, 49, 0, 0, 0, '["https://x/1.jpg"]', '', '', '', 0, 0, 0, 0, 0, '', '', '[]', '', 0, '', 'LIVE', '', NULL, NULL, NULL, NULL, '2026-12-25T11:04:57.067299+00:00', '', '', 0, '', '', 0, '', '', 0, 0, '', NULL);
INSERT INTO public.products_raw VALUES (1, 1, '', '1688_1', 'Lamp', 0, '', '', '{"source_id": "1688_1", "title": "Lamp"}', '2026-12-25T11:04:57.068056+00:00');
INSERT INTO public.settings VALUES ('instagram_auto_reply_enabled', 'false');
INSERT INTO public.settings VALUES ('instagram_reply_rules', '[]');
INSERT INTO public.settings VALUES ('instagram_dm_reply_enabled', 'false');
INSERT INTO public.settings VALUES ('instagram_dm_rules', '[]');
INSERT INTO public.settings VALUES ('instagram_webhook_token', 'dropos_webhook_secret');
INSERT INTO public.settings VALUES ('niche', 'couple gifts & romantic products');
INSERT INTO public.settings VALUES ('min_margin', '60.0');
INSERT INTO public.settings VALUES ('min_score', '6.0');
INSERT INTO public.settings VALUES ('min_orders', '100');
INSERT INTO public.settings VALUES ('min_rating', '4.5');
INSERT INTO public.settings VALUES ('sell_markup_low', '3.5');
INSERT INTO public.settings VALUES ('sell_markup_mid', '2.8');
INSERT INTO public.settings VALUES ('sell_markup_high', '2.2');
INSERT INTO public.settings VALUES ('exchange_rate', '0.353');
INSERT INTO public.settings VALUES ('apify_token', '');
INSERT INTO public.settings VALUES ('anthropic_key', '');
INSERT INTO public.settings VALUES ('scan_keywords', '["couple gifts", "romantic gifts for her", "gifts for boyfriend", "gifts for girlfriend", "anniversary gifts"]');
INSERT INTO public.settings VALUES ('google_sheets_id', '');
INSERT INTO public.settings VALUES ('google_sheets_credentials', '');
INSERT INTO public.settings VALUES ('public_base_url', '');
INSERT INTO public.settings VALUES ('cssbuy_username', '');
INSERT INTO public.settings VALUES ('cssbuy_password', '');
INSERT INTO public.settings VALUES ('cssbuy_source', '1688');
INSERT INTO public.settings VALUES ('captcha_2captcha_key', '');
INSERT INTO public.settings VALUES ('local_scraping_only', 'false');
INSERT INTO public.settings VALUES ('gemini_model', 'gemini-2.5-flash-lite');
INSERT INTO public.settings VALUES ('target_audience', 'couples and people buying gifts for partners, ages 18-35');
INSERT INTO public.settings VALUES ('sell_price_min', '15');
INSERT INTO public.settings VALUES ('sell_price_max', '80');
INSERT INTO public.settings VALUES ('example_products', 'matching couple bracelets, personalised photo frames, couple card games, romantic candle sets, love letter boxes, matching phone cases');
INSERT INTO public.settings VALUES ('ai_context_injection', 'false');
INSERT INTO public.settings VALUES ('instagram_backend', 'auto');
INSERT INTO public.settings VALUES ('ig_private_username', '');
INSERT INTO public.settings VALUES ('ig_private_password', '');
INSERT INTO public.settings VALUES ('ig_session_id', '');
INSERT INTO public.settings VALUES ('ig_browser_enabled', 'false');
INSERT INTO public.settings VALUES ('ig_browser_headed', 'true');
INSERT INTO public.settings VALUES ('ig_poll_minutes', '5');
INSERT INTO public.settings VALUES ('ig_country', 'GE');
INSERT INTO public.settings VALUES ('ig_country_code', '995');
INSERT INTO public.settings VALUES ('ig_locale', 'ka_GE');
INSERT INTO public.settings VALUES ('ig_timezone_offset', '14400');
INSERT INTO public.settings VALUES ('ig_proxy', '');
INSERT INTO public.settings VALUES ('ig_delay_min', '1.5');
INSERT INTO public.settings VALUES ('ig_delay_max', '4.0');
INSERT INTO public.settings VALUES ('ig_quiet_start', '1');
INSERT INTO public.settings VALUES ('ig_quiet_end', '7');
INSERT INTO public.settings VALUES ('ig_post_jitter_min', '20');
INSERT INTO public.settings VALUES ('content_provider', 'auto');
INSERT INTO public.settings VALUES ('content_rewrite_enabled', 'true');
INSERT INTO public.settings VALUES ('anthropic_model', 'claude-opus-5');
INSERT INTO public.settings VALUES ('openai_model', 'gpt-5-mini');
INSERT INTO public.settings VALUES ('post_schedule_enabled', 'false');
INSERT INTO public.settings VALUES ('post_times', '["19:00", "21:00"]');
INSERT INTO public.settings VALUES ('post_timezone', 'Asia/Tbilisi');
INSERT INTO public.settings VALUES ('posts_per_slot', '1');
INSERT INTO public.settings VALUES ('autopilot_enabled', 'false');
INSERT INTO public.settings VALUES ('auto_scan_enabled', 'true');
INSERT INTO public.settings VALUES ('scan_interval_hours', '12');
INSERT INTO public.settings VALUES ('auto_approve_enabled', 'true');
INSERT INTO public.settings VALUES ('auto_approve_min_score', '7.0');
INSERT INTO public.settings VALUES ('auto_approve_verdicts', '["top_priority", "strong_candidate"]');
INSERT INTO public.settings VALUES ('auto_clean_images', 'true');
INSERT INTO public.settings VALUES ('auto_reject_pending_days', '0');
INSERT INTO public.settings VALUES ('max_posts_per_day', '2');
INSERT INTO public.settings VALUES ('lead_keywords', '["order", "buy", "price", "how much", "want", "ship", "delivery", "\u10e4\u10d0\u10e1\u10d8", "\u10e8\u10d4\u10d9\u10d5\u10d4\u10d7\u10d0", "\u10db\u10d8\u10dc\u10d3\u10d0", "\u10e0\u10d0 \u10e6\u10d8\u10e0\u10e1", "\u10d5\u10d8\u10e7\u10d8\u10d3\u10d8", "\u10db\u10d8\u10ec\u10dd\u10d3\u10d4\u10d1\u10d0"]');
INSERT INTO public.settings VALUES ('store_name', 'Tskvili');
INSERT INTO public.settings VALUES ('gemini_key', 'old-gemini');
INSERT INTO public.settings VALUES ('instagram_access_token', 'OLD-TOKEN');
INSERT INTO public.settings VALUES ('instagram_user_id', '178410');
INSERT INTO public.settings VALUES ('instagram_username', 'tskvili.ge');
INSERT INTO public.settings VALUES ('instagram_api_host', 'instagram');
INSERT INTO public.settings VALUES ('instagram_token_expires_at', '2027-01-30T10:00:00+00:00');
INSERT INTO public.settings VALUES ('ingest_api_token', 'old-ingest-token');
SELECT pg_catalog.setval('public.activity_log_id_seq', 1, true);
SELECT pg_catalog.setval('public.admin_users_id_seq', 1, true);
SELECT pg_catalog.setval('public.ai_recommendations_id_seq', 1, false);
SELECT pg_catalog.setval('public.brand_keywords_id_seq', 5, true);
SELECT pg_catalog.setval('public.brands_id_seq', 3, true);
SELECT pg_catalog.setval('public.comment_reply_log_id_seq', 1, true);
SELECT pg_catalog.setval('public.enrichment_log_id_seq', 1, false);
SELECT pg_catalog.setval('public.inbox_messages_id_seq', 3, true);
SELECT pg_catalog.setval('public.jobs_id_seq', 1, true);
SELECT pg_catalog.setval('public.pipeline_products_id_seq', 1, false);
SELECT pg_catalog.setval('public.post_log_id_seq', 1, true);
SELECT pg_catalog.setval('public.products_id_seq', 1, true);
SELECT pg_catalog.setval('public.products_raw_id_seq', 1, true);
ALTER TABLE ONLY public.activity_log
    ADD CONSTRAINT activity_log_pkey PRIMARY KEY (id);
ALTER TABLE ONLY public.admin_users
    ADD CONSTRAINT admin_users_email_key UNIQUE (email);
ALTER TABLE ONLY public.admin_users
    ADD CONSTRAINT admin_users_pkey PRIMARY KEY (id);
ALTER TABLE ONLY public.ai_recommendations
    ADD CONSTRAINT ai_recommendations_pkey PRIMARY KEY (id);
ALTER TABLE ONLY public.brand_keywords
    ADD CONSTRAINT brand_keywords_brand_id_keyword_key UNIQUE (brand_id, keyword);
ALTER TABLE ONLY public.brand_keywords
    ADD CONSTRAINT brand_keywords_pkey PRIMARY KEY (id);
ALTER TABLE ONLY public.brands
    ADD CONSTRAINT brands_pkey PRIMARY KEY (id);
ALTER TABLE ONLY public.brands
    ADD CONSTRAINT brands_slug_key UNIQUE (slug);
ALTER TABLE ONLY public.comment_reply_log
    ADD CONSTRAINT comment_reply_log_comment_id_key UNIQUE (comment_id);
ALTER TABLE ONLY public.comment_reply_log
    ADD CONSTRAINT comment_reply_log_pkey PRIMARY KEY (id);
ALTER TABLE ONLY public.enrichment_log
    ADD CONSTRAINT enrichment_log_pkey PRIMARY KEY (id);
ALTER TABLE ONLY public.inbox_messages
    ADD CONSTRAINT inbox_messages_external_id_key UNIQUE (external_id);
ALTER TABLE ONLY public.inbox_messages
    ADD CONSTRAINT inbox_messages_pkey PRIMARY KEY (id);
ALTER TABLE ONLY public.jobs
    ADD CONSTRAINT jobs_pkey PRIMARY KEY (id);
ALTER TABLE ONLY public.pipeline_products
    ADD CONSTRAINT pipeline_products_pkey PRIMARY KEY (id);
ALTER TABLE ONLY public.post_log
    ADD CONSTRAINT post_log_pkey PRIMARY KEY (id);
ALTER TABLE ONLY public.products
    ADD CONSTRAINT products_pkey PRIMARY KEY (id);
ALTER TABLE ONLY public.products_raw
    ADD CONSTRAINT products_raw_job_id_source_id_key UNIQUE (job_id, source_id);
ALTER TABLE ONLY public.products_raw
    ADD CONSTRAINT products_raw_pkey PRIMARY KEY (id);
ALTER TABLE ONLY public.products
    ADD CONSTRAINT products_source_id_key UNIQUE (source_id);
ALTER TABLE public.products
    ADD CONSTRAINT products_stage_check CHECK ((stage = ANY (ARRAY['SCRAPED'::text, 'ENRICHED'::text, 'TEXT_REMOVAL'::text, 'REVIEWED'::text, 'QUEUED'::text, 'LIVE'::text, 'REJECTED'::text, 'EXCEPTION'::text]))) NOT VALID;
ALTER TABLE ONLY public.settings
    ADD CONSTRAINT settings_pkey PRIMARY KEY (key);
CREATE INDEX idx_activity_kind ON public.activity_log USING btree (kind);
CREATE INDEX idx_activity_ts ON public.activity_log USING btree (ts);
CREATE INDEX idx_ai_rec_dismissed ON public.ai_recommendations USING btree (dismissed);
CREATE INDEX idx_ai_rec_type ON public.ai_recommendations USING btree (analysis_type);
CREATE INDEX idx_bkw_brand ON public.brand_keywords USING btree (brand_id, status);
CREATE INDEX idx_enr_log_injected ON public.enrichment_log USING btree (snippet_injected);
CREATE INDEX idx_enr_log_ts ON public.enrichment_log USING btree (ts);
CREATE INDEX idx_inbox_handled ON public.inbox_messages USING btree (handled);
CREATE INDEX idx_products_brand ON public.products USING btree (brand_id);
CREATE INDEX idx_products_category ON public.products USING btree (category);
CREATE INDEX idx_products_source_id ON public.products USING btree (source_id);
CREATE INDEX idx_products_source_platform ON public.products USING btree (source);
CREATE INDEX idx_products_stage ON public.products USING btree (stage);
CREATE INDEX idx_products_stage_created ON public.products USING btree (stage, created_at);
