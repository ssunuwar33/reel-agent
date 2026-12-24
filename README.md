# 🎬 Reel Agent + 🧠 Strategy Agent: a fully automatic Shorts/Reels channel (100% free setup)

Two AI agents run your YouTube Shorts + Facebook Reels channel by themselves, on GitHub Actions (your computer can be off). There are no approvals: it researches, makes and posts on its own, and logs everything.

## 🧠 Strategy Agent: who, what and when
- **4 target regions** (in `strategy/strategy.json`):

  | Region | Countries | Starting post time |
  |---|---|---|
  | South Asia (main) | India, Nepal, Bhutan, Bangladesh, Pakistan | 14:00 UTC = 7:30 pm India, 7 pm Pakistan, 8 pm Bangladesh |
  | Gulf (main) | UAE, Saudi Arabia, Qatar, Kuwait, Oman, Bahrain | 17:00 UTC = 9 pm UAE, 8 pm Saudi |
  | Europe | UK, Ireland, Germany, France, Netherlands, Sweden, Spain, Italy | 19:00 UTC = 7 pm UK |
  | USA | United States | 01:00 UTC = 8 pm New York |

- **3 reels a day by default:** South Asia and the Gulf every day, with Europe and USA on alternate days. Set `reels_per_day` to 4 for all four every day.
- **Weekly review (every Monday):** it reads your YouTube Analytics (views by country, age, gender) and each reel's YouTube and Facebook results. It also searches the web for the next 7–10 days of festivals, launches, matches and exams in each region. Then it adjusts posting times (by up to 2 hours a week), themes per region and reels per day, and posts a plain-English **📊 Weekly strategy report** as a GitHub issue.
- **Where viewers leave (every Monday):** it reads each reel's YouTube retention curve and checks how many viewers are still watching at second 4. If the median falls below 70%, it adds strict intro rules for the writer (short hook, already mid-action) and weights the hook at 40% in review, and removes them again once openings recover. The weekly report gets a **Where viewers leave** section. YouTube only reports retention once a reel has enough views (usually after 2–3 days).
- These posting times are research-based starting guesses. YouTube doesn't share "when your viewers are online" through its API, so the agent learns the best times from your own reels' results.

## 🎬 Reel Agent: makes and posts each reel
For every slot, about 35 minutes before the region's prime time, it:
1. 🔎 **Researches** topics people actually stop for: proven Shorts formats (tricks that really work, "you've been doing X wrong", "what happens if…", everyday mysteries, how everyday things are made), with news only as a hook. It's told which of the channel's own recent reels did well and which flopped (views per day, straight from YouTube), suggests **5 ideas**, and a separate editor scores them (stop-scrolling power, everyday, surprise, useful, visual and showable with real 3D models, one simple idea, clear title). Only the winner is made. Each key fact is then **checked against its own source page**: facts a readable page doesn't back up are dropped, and facts whose page can't be opened or read properly (cut off, only menus) are kept but marked unconfirmed (their exact numbers aren't used); a topic is only dropped when a source contradicts it and nothing is confirmed. Straight after that, the topic's **main thing** goes through the real model search and picture check, searched as the whole base object a 3D artist would use (a frosted windshield → a car, soda slush → a soda bottle; frost, slush and steam are added in Blender). If there's no realistic model, the contest's runner-up ideas are tried next (no new research), before any script or voice is made; then up to 4 fresh research rounds per slot.
2. ✍️ **Writes** a 30–40 second English script in a calm, step-by-step explainer style: it drops you into the problem (often the obvious way failing), turns to the real answer one simple step at a time, gives one plain "why" line, and stops on the payoff so the video loops (no outro or "follow for more"). Topics mix trending facts with **"how X works"** and **"how to do X"** ideas. It also writes a question-style title ("How Blocks Balance Past A Table's Edge 🤔"). On YouTube it adds a 3–5 sentence description with search keywords (no sources), 8–10 hashtags that fit the topic, and the fixed **#fyp #goviral #viral** (change them in `config.yaml` → `posting.youtube_default_hashtags`), plus #Shorts. On Facebook it adds a one-line description, 3 topic hashtags and the same #fyp #goviral #viral.
3. 🧐 **Reviews** it. A fair editor and fact-checker scores 5 things against a clear rubric: hook (35%), retention (25%), clarity (15%), accuracy (15%) and post text (10%). The weighted average is the score. The reviewer then improves the script and scores the improved version too, up to 3 rounds, and the **best version is kept**. It posts when the best version scores **7.5/10 or more with no real fact errors** (wrong or made-up claims or numbers; style notes don't block it). A 🛡️ **safety check** rejects politics, religion debates, India–Pakistan or border issues, stereotypes, violence, and medical or money advice. If a topic fails, it tries a different topic. If that fails too, the slot is **skipped** rather than posting something weak or risky. Every post in the log shows its scores.
4. 🎙️ **Voices** it with a calm, conversational female narrator (Microsoft Ava, slightly slower and lower; Kokoro "Heart" as backup), so a reel is never silent. ElevenLabs is an optional upgrade.
5. 🧱 **Finds real 3D models** (`agent/references.py`, `agent/models3d.py`). First a **casting** step writes a *recipe* for every thing the reel shows, the way a 3D artist thinks: what it really looks like, which real object it's built from, and which effects go on top (a comet = an asteroid model + a glowing tail; a shooting star = a small rock + a fire trail; steam, lightning or heat flow = effects only). Then it searches **five free, no-credit sources** for each base object and Claude picks the best-looking one from one grid: **Sketchfab** (CC0 or Free Standard only; never CC BY, NC, ND, Editorial, paid or "NoAI"), **Poly Haven** (CC0, photoreal everyday objects), **NASA 3D Resources** (copyright-free spacecraft, rockets, asteroids, and real planet maps that become real globes), **BlenderKit** (free models only, CC0 or Royalty Free: commercial use with no credit; realistic ones ranked first) and, for simple shapes only (a jar, a can), **Sculta**. **People** (and hands) aren't searched: they're made as **real-looking, dressed humans** with MakeHuman's MPFB for Blender (CC0 skins, hair, clothes; any age, gender, skin tone and outfit), posed with a real skeleton (stand, walk, point, look up, hold, sit, wave…) and changing pose on the beat. They're installed and cached by `python -m agent.humans setup`; if that kit is missing, no person is drawn (never a fake). Toy-like models are thrown out before the pick (low poly, PS1/retro, stylised, cartoon, voxel, or far too few faces), and the picker rejects anything that isn't that exact thing (a carrot cake is not a Christmas pudding). Detailed models are simplified automatically; models that worked are remembered for next time. If the **main** thing of a story can't be found in any source (and no effect can show it), the topic is dropped and the next one is tried. Real things are never faked from boxes and cylinders. When NASA models are used, "3D: NASA" is added to the descriptions. Each run saves `models.json` (name, author, licence, link). Settings: `config.yaml` → `models3d:`.
6. 🎞️ **Animates** it in **Blender** (headless, Cycles renderer) on GitHub. After the script is approved, a **director** step (Claude Code) writes a short Blender script for every scene using the toolkit in `blender/kit.py`. It models the real things the script talks about with real materials, real sky lighting and shadows, physics, cutaways and glowing air or water flows. **Every surface is a real one**: wood, concrete, brick, fabric, metal, marble, tiles, grass, sand… automatically get a photo-scanned Poly Haven (CC0) texture at their real-world size, and other materials get fine surface detail so nothing looks like smooth plastic. Every scene is lit by a real sky photo (HDRI) that matches its sky, and studio scenes get light and reflections from a real studio photo. **2D engine (current default, `video.engine: 2d`):** instead of real 3D, Claude draws every scene in a 2.5D style that looks like a soft 3D render (solid objects in three-quarter view with lit faces, shine, rounded edges, contact shadows, perspective counters and roads, blurred backgrounds; boxes can turn in space via `K.box3d`/`K.spinY`, plus `K.cyl3d`, `K.sphere3d`, `K.slab`) — an animated illustration (SVG + GSAP via `hyperframes/lib/kit2d.js`: drops, pops, zooms, growing levels, flows, bubbles, cold/heat waves, arrows, labels, ticks), in one fixed palette and outline style, with every action on its spoken word. Invisible things (air, cold, heat, pressure) are drawn as bubbles, waves and arrows. **Real pictures inside the 2.5D scenes:** the real 3D models found for the story (BlenderKit, Poly Haven, Sketchfab, NASA — no-credit licences only) are rendered alone in Blender from 6 angles on a see-through background, so they look like real objects and can turn (`K.sprite`, `K.turnSprite`); people are real-looking MakeHuman humans in a few poses (`K.person`, `K.pose`); objects with no model become cut-outs of free Pexels photos (rembg with the Apache-2.0 isnet model); and real Pexels photos of the place become backgrounds that move in 3D using their depth (Depth Anything V2 Small, Apache-2.0: `K.photoBg`, `K.photoPan`, `K.photoPush`). Photos need a free `PEXELS_API_KEY` secret; without it, models and drawn sets are used. Scenes render in seconds with HyperFrames; Claude checks 3 frames of every scene and redraws the wrong ones once. Switch back with `video.engine: blender`. **3D filming is automatic, not guessed:** every scene starts from a ready, tested set (`stage()`: kitchen, table, room, road, outdoor, studio, night street) with real surfaces; the camera frames itself from the real size of the thing being talked about (close / medium / wide, so small things like an ice cube get a truly close shot); a soft film key, fill and rim light is added around the subject automatically; and each preview's brightness is measured and corrected before rendering. The AI only decides what's in the scene and what happens. Every script is safety-checked (Blender modules only, no file or network access), test-built, and fixed once by Claude if it errors. After the art review fixes scenes, the **new test frames are checked again** (fixes aren't taken on its word); a scene that still shows the problem gets one more focused fix. Any scene that still fails, or doesn't fit the time budget, falls back to the older **Three.js** version. Scenes render at **720×1280** with 10 samples and 12 fps, then get motion-smoothed to 30 fps and sharpened to 1080×1920; a scene estimated slower than ~22 min first gets **lighter render settings** (fewer lamps, thinner mist, simpler models and light paths, same scene) and is measured again; only if it's still too slow for the time budget (170 min per reel) does it drop to 540×960 (never lower). After rendering, Claude **looks at 3 frames of every scene** next to its narration; scenes that don't show what's said, are near-empty, show the named thing tiny, cut a person off or fake a real thing are fixed and rendered again once (30 min are kept back for this). GitHub time is free for this public repo, so the agent starts making a reel up to 4 hours before its posting time. Settings are in `config.yaml` → `blender:` (`video.engine: threejs` switches back to the old look). Scenes are joined with a **different transition each cut**, and the sound has **whooshes, impacts, pops and dings** plus an **original music bed** (made fresh for each reel, royalty-free) that ducks under the narrator. **HyperFrames** adds pop-in captions, a title and a progress bar. Output is 1080×1920 (9:16), 30 fps, loudness -14 LUFS. A reel takes about 2.5–3.5 hours on a public repo's 4-CPU machines (most of it rendering).
7. 🔍 **Final check:** Claude watches stills from the finished reel against the narration (does each moment show what's said, do real things look real, any broken or backup scenes, would a normal viewer understand) and writes a pass/fail into the run report. It **blocks** (`quality_check.block: true`): bad scenes have already been re-made once by then, so a reel that still fails isn't posted (it stays in the run's artifacts). Set `block: false` for watch-only.
8. 🚀 **Posts** to YouTube Shorts, your Facebook Page and Instagram at the slot time, then logs it in the **📢 Reel Agent log** issue and saves it to memory. If Instagram refuses an upload, it retries, then gives Instagram the copy already posted on Facebook. If the Claude plan's usage limit runs out but resets in time, it waits and tries again instead of skipping the slot.

It also posts to Instagram Reels (Setup 5b). To pause any platform, remove it from `posting.platforms` in `config.yaml`.

---

## 💰 Costs: free by default
| Part | Free setup (default) | Optional paid upgrade |
|---|---|---|
| AI brain (research, script, review, strategy) | **Your Claude Pro/Max plan via Claude Code** (no API fees, if you add `CLAUDE_CODE_OAUTH_TOKEN`), otherwise **Google Gemini free tier** | Claude API (`ai.provider: claude`): pay per use, about $20–55/month |
| Trend research | **Free trend feed**: Google News per country, Wikipedia most-read, YouTube popular, plus Gemini's Google Search when the free quota allows | Claude web search |
| Voice | **Microsoft Ava (free)**, with Kokoro (free, offline) as backup | ElevenLabs "Abby" (`voice.provider: elevenlabs`) |
| Stock video, YouTube API, Facebook API | Free | — |
| GitHub Actions | **Free**: GitHub Pro includes enough for 3 reels a day; public repos are always free | — |

**Free-tier notes:** Gemini's free tier has daily request limits (the agent spreads work across several Gemini models and falls back automatically), and Google may use free-tier prompts to improve its products. Quality is good but a step below Claude. To stay at $0 on GitHub, set your Actions budget to $0 with "stop usage" on (Settings → Billing → Budgets).

---

## 🛠️ Setup (one time)

### 1. Put the project on GitHub
Create a repository and upload every file, including the hidden `.github` folder (GitHub Desktop is easiest). Then go to **Settings → Actions → General → Workflow permissions** and choose **Read and write**.

### 2. Use your Claude Pro plan (no API fees, recommended if you have Pro or Max)
1. On your computer, install Claude Code: `npm install -g @anthropic-ai/claude-code` (needs Node.js 18+ from nodejs.org).
2. Run `claude setup-token`. A browser opens: log in with your Claude account and approve.
3. Copy the long token it prints (it starts with `sk-ant-oat`). It's valid for **1 year**; set a calendar reminder to make a new one.
4. Add it as the GitHub secret **`CLAUDE_CODE_OAUTH_TOKEN`**. With `ai.provider: auto` (the default), the agent now thinks with your Claude plan and has live web search.

Good to know:
- It uses your plan's normal usage limits, **shared with your own Claude chats**. 3 reels a day plus a weekly review usually fits, but on heavy chat days you may hit the limit. If that happens, the agent finishes that reel with free Gemini (`fallback_to_gemini: true`), so add the free `GEMINI_API_KEY` below as a backup.
- Don't also add `ANTHROPIC_API_KEY` unless you want to pay per use. (The agent hides it from Claude Code so it can't silently switch to API billing.)
- Treat the token like a password. Anyone with it can use your Claude plan.

### 3. API keys (both free)
| Secret | Where |
|---|---|
| `GEMINI_API_KEY` | **aistudio.google.com** → Get API key → Create API key (free, no credit card) |
| `PEXELS_API_KEY` | pexels.com/api (free) |
| `SKETCHFAB_TOKEN` | sketchfab.com → free account → Settings → **Password & API** → API token. Lets the agent download real 3D models (only licences that need **no credit**: CC0 and Sketchfab Free Standard) |

If you set up step 2, Gemini is just the backup brain. Optional paid upgrades, only if you want them later: `ANTHROPIC_API_KEY` (then set `ai.provider: claude`) and `ELEVENLABS_API_KEY` (then set `voice.provider: elevenlabs`).

### 4. YouTube (posting + analytics)
1. Go to console.cloud.google.com → create a project → enable **YouTube Data API v3** *and* **YouTube Analytics API**.
2. On the **OAuth consent screen**, choose External, add yourself, then **Publish app** (otherwise your login expires every 7 days).
3. Go to **Credentials → OAuth client ID → Desktop app** and download the file as `client_secret.json`.
4. On your computer: `pip install google-auth-oauthlib`, then `cd tools`, then `python get_youtube_token.py`. It asks for **upload + read stats + analytics** access. Copy `YT_CLIENT_ID`, `YT_CLIENT_SECRET` and `YT_REFRESH_TOKEN`.
   *(If you made a token earlier, run this again: the strategy agent needs the new analytics permission.)*
5. ⚠️ YouTube locks videos uploaded by new, unaudited API projects as **private**. Submit the free **"YouTube API Services – Audit and Quota Extension Form"** so they can be public.

### 5. Facebook Page (posting + insights)
1. developers.facebook.com → My Apps → **Create app** (Business type). Development mode is fine, since it only posts to your own Page.
2. Meta Business Suite → Settings → Users → **System users** → Add (Admin role).
3. On the system user, **Add assets**: your Page (full control) and the app from step 1 (full control).
4. **Generate token**: pick the app, expiration **Never**, permissions `pages_show_list`, `pages_read_engagement`, `pages_manage_posts`, **`read_insights`** (for the weekly review) and `business_management`.
5. Open `https://graph.facebook.com/me/accounts?access_token=TOKEN` in your browser. For your Page, `"id"` is **`FB_PAGE_ID`** and `"access_token"` is **`FB_PAGE_ACCESS_TOKEN`**. Don't share this page; it shows your tokens.
6. To pause Facebook later, remove `facebook` from `posting.platforms` in `config.yaml`.

### 5b. Instagram (posting)
1. Make your Instagram a **Professional** account (Business or Creator) and **link it to your Facebook Page** (Instagram app → Settings → Accounts Centre, or Page settings → Linked accounts).
2. Meta Business Suite → Settings → **Instagram accounts**: check it's listed. Then on your system user, **Add assets** → the Instagram account (full control).
3. **Generate token** again on the system user, with the Setup 5 permissions **plus** `instagram_basic` and `instagram_content_publish`. Redo the `me/accounts` step and update `FB_PAGE_ACCESS_TOKEN` with the new Page token.
4. Open `https://graph.facebook.com/v25.0/PAGE_ID?fields=instagram_business_account&access_token=PAGE_TOKEN`. The `"id"` inside `instagram_business_account` is **`IG_USER_ID`**.
5. **`IG_ACCESS_TOKEN`**: the same Page token as `FB_PAGE_ACCESS_TOKEN`.

### 6. Add the secrets
Go to **Settings → Secrets and variables → Actions → New repository secret** and add:
`CLAUDE_CODE_OAUTH_TOKEN` (your Claude plan), `GEMINI_API_KEY`, `PEXELS_API_KEY`, `SKETCHFAB_TOKEN`, `YT_CLIENT_ID`, `YT_CLIENT_SECRET`, `YT_REFRESH_TOKEN`, `FB_PAGE_ID`, `FB_PAGE_ACCESS_TOKEN`, `IG_USER_ID`, `IG_ACCESS_TOKEN`

### 7. Test before going live
1. **Actions → "1 · Autopilot" → Run workflow** → pick a region, leave **post** off and tick **demo**. This is a free test of the video pipeline; download the reel from the run's *Artifacts*.
2. Run it again with **demo off** (post still off). This is a real AI-researched reel for that region, made but not posted.
3. Happy with it? Do nothing else: the hourly schedule is already on and starts posting at the next slot.
4. Optional: **Actions → "2 · Weekly strategy review" → Run workflow** to see your first report.

Install the **GitHub mobile app** and subscribe to the **📢 Reel Agent log** issue to get a notification for every post.

---

## 🎛️ Controls

**Reels per day / regions:** `strategy/schedule.json` is yours and the Strategy Agent never changes it. Now: **UK and US only, 2 reels a day**: UK at 6 pm UK time and US at midnight UK time (7 pm New York, 4 pm Los Angeles), every day, times pinned so each reel gets its own Claude usage window. South Asia and the Gulf are `off`; remove them from `off` (and raise `reels_per_day`) to bring them back. Per-region names, countries, themes and times in its `slots` override `strategy.json`.
| You want to… | Do this |
|---|---|
| **Pause everything** | Settings → Secrets and variables → Actions → **Variables** → add `AUTOPILOT` = `off` (set to `on` or delete it to resume) |
| 4 reels a day | `strategy/strategy.json` → `"reels_per_day": 4` |
| Change a region's time, countries or themes | Edit its entry in `strategy/strategy.json` (`time_utc` must use an hour in `allowed_hours_utc`) |
| Ban a topic | Add it to `avoid_topics` in `strategy/strategy.json` |
| Change voice, 3D, captions | `config.yaml` |
| See today's plan | `python -m agent.strategy show` |
| Make one reel locally (never posts) | `python -m agent.create --region gulf` (or `--demo`) |

## 🧠 Memory & files
- `memory/history.json`: every reel made, skipped or posted, with region, slot, topic, links and video IDs.
- `strategy/strategy.json`: the current plan (the Strategy Agent edits it weekly).
- `strategy/reports/`: every weekly report.
- Each run keeps the reel, script and HyperFrames project as a downloadable **artifact for 5 days**.

## 🎞️ Video tech
- **Production polish** (all in `config.yaml`):
  - **First second:** scene 1 opens on dramatic motion (snapping, collapsing, bursting) and the voice starts straight away.
  - **2-second rule:** any line longer than 2.5 s cuts to a second camera angle partway through (wide → close-up → wide from the other side) inside the same Blender scene, with a soft tick on each cut (`video.max_shot_seconds`, `video.split_over_seconds`).
  - **9:16 safe zone:** the 3D subject, labels, title, progress bar and captions stay inside 10–90% of the width and 15–80% of the height, clear of the app's like/comment/share buttons. Labels that would be cut off in a close-up hide for that shot.
  - **Lighting:** `three_point()` in `blender/kit.py` gives hero objects a warm key light, a soft cool fill and a rim light from behind.
  - **Transitions:** a **whip-pan** (fast slide with motion blur) joins the other transitions.
  - **Colour:** a gentle finishing grade: +5% contrast, warm highlights, cool shadows (`video.grade`).
  - **Sound:** the music ducks about 9 dB under the voice (15 ms attack, 200 ms release, `audio.duck`); a 0.25 s pause before "Instead," / "But" builds a beat of tension (`audio.turn_pause`); the final loudness is −14 LUFS, −1.5 dBTP, range 7 LU.
  - **Loop ending:** when it reads naturally, the last line runs straight back into the first line when the video replays.
- `hyperframes/lib/scenes3d.js`: 6 Three.js 3D models (planet, atom, DNA, molecule, galaxy, black hole).
- `hyperframes/lib/composer3d.js`: builds each scene from the writer's plan: 12 worlds, ~40 animated objects, the presenter character, 8 camera moves, particles and background scenery.
- **Custom 3D models:** for each video the script writer designs the specific things the script talks about (a stadium, a dam, a jet engine…) from simple 3D parts, with cutaways, glowing parts and moving airflow/water particles to show how they work. The ready-made objects are a backup.
- `agent/scene3d.py`: checks and lays out each scene plan (nothing overlaps the character or captions), renders the scenes, and joins them with FFmpeg transitions.
- `agent/sound.py`: makes the sound effects and the music bed (4 moods: upbeat, chill, epic, mysterious) and mixes them under the voice. Drop your own `.mp3` files in `assets/music` to use those instead.
- Settings live in `config.yaml` under `video:` (`visual_mode`, `transition_seconds`, `render_workers`) and `audio:` (music on/off, volumes, effects on/off). A reel takes about 5–10 minutes to render.
- HyperFrames 0.10.15, Three.js 0.187 and GSAP are pinned in `package.json`. If HyperFrames fails, a simpler FFmpeg edit is used automatically.

## ⏰ If reels don't post on time (GitHub's timer)

GitHub's built-in timer is "best effort": on busy days it starts scheduled runs late or skips them.
The autopilot copes with this: it checks every hour, makes a slot up to 2.5 hours late rather than
missing it, and never makes the same slot twice. For on-time posting, add a free outside timer
that pings GitHub every hour (about 5 minutes, one time):

1. **Make a GitHub token.** Go to GitHub → Settings → Developer settings → Fine-grained tokens →
   Generate new token. Under Repository access, choose only `reel-agent`. Under Permissions, set
   Actions to "Read and write". Set it to expire in a year and copy the token.
2. **Make a free account at [cron-job.org](https://cron-job.org)** and create a cron job:
   - URL: `https://api.github.com/repos/ssunuwar33/reel-agent/actions/workflows/autopilot.yml/dispatches`
   - Schedule: every hour at minute 25
   - Advanced → Request method: `POST`
   - Headers: `Authorization: Bearer <your token>`, `Accept: application/vnd.github+json`,
     `Content-Type: application/json`
   - Request body: `{"ref":"main","inputs":{"region":"auto","post":true}}`
3. Save it and use "Test run". You should see a new run in the Actions tab within a minute.

`region: auto` means "make whichever slot is due, if any", exactly like the built-in timer. Both
timers can run together safely.

**GitHub minutes:** this repo is private, so GitHub counts minutes. A reel takes about 15-20 minutes
and each hourly check about 1 minute, so 3 reels a day uses about 2,300 minutes a month. GitHub
Free includes 2,000 and GitHub Pro includes 3,000. Making the repo public makes Actions minutes free
(your secrets stay hidden, but the code, memory and strategy files become visible).

## 🆘 Troubleshooting
- **Nothing posted at a slot:** check the 📢 log issue and the **Actions** tab. GitHub's own timer often starts runs late or skips them, so set up the free outside timer (see "If reels don't post on time"). The agent still makes a slot if it starts up to 2.5 hours late. It skips a slot that already got a reel for that region within 3 hours, including one you started by hand.
- **Every check says "Autopilot is paused":** the `AUTOPILOT` variable is set to `off` (Settings → Secrets and variables → Actions → **Variables**). Delete it or set it to `on`. Runs you start by hand still work while it's paused.
- **"Skipped" in the log:** no version of the script was good enough. The log shows the best score and the reviewer's main notes. Every reviewer reply is saved in **`review_debug.json`** inside that run's *Artifacts*. Settings in `config.yaml`: `min_review_score` (target, 7) and `fallback_min_score` (if nothing reaches the target, the best safe, fact-checked version still posts if it scores at least this; default 6). Fact errors and unsafe topics always block posting.
- **Speed:** tools are cached between runs (HyperFrames, Three.js, Chrome, Claude Code and voice models; Claude Code refreshes weekly), so setup takes about 1 minute per reel. The first run of each week rebuilds the cache and takes a few minutes longer.
- **YouTube video private:** the audit isn't approved yet (Setup 4.5).
- **"FB_PAGE_ID / FB_PAGE_ACCESS_TOKEN secret is missing or empty":** add both secrets (Setup 5). Until then reels post to YouTube only, and the log marks them "partly posted".
- **"IG_USER_ID / IG_ACCESS_TOKEN secret is missing or empty":** add both secrets (Setup 5b).
- **Instagram error naming a permission:** regenerate the token with `instagram_basic` + `instagram_content_publish` (Setup 5b step 3).
- **Facebook permission or token error:** use a *Page* token with the permissions in Setup 5.
- **Custom 3D model looks wrong:** each run's *Artifacts* include `scenes3d.json`, which has the exact scene plans and models used. If a model can't be built, that scene falls back to a ready-made object.
- **"All free Gemini options failed":** the free daily limit was used up (usually from many manual test runs). It resets the next day; the slot is simply skipped.
- **Weekly report says analytics "unavailable":** re-run `get_youtube_token.py` (new permissions), or the channel is too new. YouTube hides demographics until there are enough views.
- **"Claude Code error (rate_limit)" or "usage limit" in the log:** your Claude plan's limit was reached (it resets after a few hours). The reel is finished with free Gemini if `GEMINI_API_KEY` is set. To use less, lower `reels_per_day` to 3 or keep `claude_code.model` on Sonnet.
- **"Claude Code error (authentication…)" after about a year:** the token expired. Run `claude setup-token` again and update the `CLAUDE_CODE_OAUTH_TOKEN` secret.
