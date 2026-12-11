# The Ecom skill

11 Claude skills that find a viral store, reverse engineer it and launch your own version.

Free, MIT, no signup, no API key. The tools are plain Python that read public
data (a store's public pages and catalogue, the public ad libraries) and your
own files.

One finds the most viral stores right now. Another reverse engineers their
marketing: offers, hooks, ads, channels, tracking. One sources the product,
with your real margin after fees. Another rebuilds the store as your own
brand: your name, your words, your photos, a fast product page with checkout.
And the craziest part: connect Claude to PostHog and it watches your visitors,
finds the exact step where they leave, proposes the fix, and tests which
version of your page makes the most money.

It rebuilds what a store does, never what it owns. And nothing is ordered,
published, sent or refunded until you say yes.

## Install

Paste this into Claude:

```
https://github.com/Jakeschincariol/ecom-skill

install skill
```

Or as a plugin, in Claude Code:

```
/plugin marketplace add Jakeschincariol/ecom-skill
/plugin install ecom-skill@ecom-skill
```

Claude Code namespaces plugin skills, so installed as a plugin they show up as
`/ecom-skill:ecom-scout` and so on. Copy the folders instead if you want plain
`/ecom-scout`:

```bash
git clone https://github.com/Jakeschincariol/ecom-skill.git
cp -r ecom-skill/ecom-* ~/.claude/skills/
```

Project-local instead of global: copy the same folders into your repo's
`.claude/skills/`. No Claude Code at all? Paste any single `SKILL.md` at the
top of a chat and it runs as a mode. You lose the Python tools, but the method
works.

The tools need Python 3.8 or newer. Nothing to pip install. Your settings live
in `store/config.json`: copy `ecom-books/config.example.json` there and make
every number yours.

### Then connect PostHog

The growth loop runs on your own PostHog project, through PostHog's official
MCP server. PostHog is free to start.

- **Claude app:** Settings → Connectors → PostHog → Connect, then sign in.
- **Claude Code:**

```bash
claude mcp add --transport http posthog https://mcp.posthog.com/mcp -s user
```

Sign-in is OAuth. You never paste an API key into Claude.

## The eleven

| command | job | what it does |
| --- | --- | --- |
| `/ecom-scout` | Store Scout | Collects public evidence for each candidate store (the views, the active ads, the day it first showed up, the price), scores it 0-100 on a formula you can read, and pulls a store's public catalogue where the platform exposes it. |
| `/ecom-spy` | Ad Spy | Reverse engineers a store's marketing from public sources: announcement bar, offers, price points, tracking pixels and apps, plus the ads you find in the Meta Ad Library and TikTok's library. Reports hooks, channel split and posting cadence. |
| `/ecom-source` | Sourcer | Compares supplier quotes on landed cost and margin after card fees, refuses counterfeits and trademarks, flags missing safety marks, and proposes a sample order that waits for your yes. |
| `/ecom-build` | Site Builder | Builds your own store as a fast static site from your own brand and product files: product page, bundle, Stripe Payment Link checkout, honest delivery promise, policies. Then sweeps it for anything copied. |
| `/ecom-growth` | Growth Analyst | Connects to your PostHog project, finds the funnel step where visitors leave, takes it to the session replays to learn why, proposes one fix, and reads the experiment as a chance to win. |
| `/ecom-price` | Pricer | What one sale really leaves you, break-even ROAS, the most you can pay for a customer, bundle math, honest compare-at prices. |
| `/ecom-copy` | Copywriter | Writes the product page from your facts, then lints it for fake scarcity, fake countdowns, reviews you don't have, and claims you can't back. |
| `/ecom-ads` | Ad Maker | Hook bank, 9:16 scripts with a timed shot list, and a lint for missing creator disclosure before anything runs. |
| `/ecom-support` | Support Agent | Sorts each customer message, finds the order, drafts a reply from your policies. Sends nothing. |
| `/ecom-ship` | Shipper | Every order in one file, tracking and delivery, late orders flagged with the next step, a delivery promise your site can keep. |
| `/ecom-books` | Bookkeeper | One ledger for every dollar: profit and loss by month, unit economics per order, and a monthly spending cap the other skills check. |

## How to use it

Everything lands in a `store/` folder in your project, and each skill reads
what the last one wrote:

```
scout -> spy                              (find it, take it apart)
source -> price                           (can you make money on it?)
build -> copy -> ads                      (your own store, your own words)
growth -> build -> growth                 (the loop: find the leak, fix it, test it)
support / ship / books                    (run it)
```

An example. The stores and the supplier here are example data, made up for
the video: Lumora is the viral store, Goldhour is yours, Brightway is the
factory.

1. **`/ecom-scout`** ranks five candidates. Lumora scores 95: a sunset lamp
   with 41.2M views, 8 weeks old, 148 active ads, $49, about $612K a month.
   The score is 30 for views, 15 for how recent it is, 20 for ads, 15 for the
   price band and 15 for revenue, so you can see why.
2. **`/ecom-spy`** on Lumora's homepage: free shipping over $50, buy 2 get 1
   free, a bundle and 10% off. Meta and TikTok pixels, Klaviyo, Loox and Rebuy
   apps. Of the 8 ads you recorded, 62.5% run on TikTok. The top hook, "POV:
   your room at 6pm", has run the longest, 56 days.
3. **`/ecom-source`** compares quotes. Brightway's lamp lands at $8.90 ($6.80
   plus $2.10 shipping). At $49 that leaves $38.38 after the $1.72 card fee, a
   78.3% margin. A supplier listing a "1:1 replica" that uses Lumora's name is
   stopped. The sample is proposed at $8.90: "sure, go ahead" is refused, "yes,
   order 1 sample for $8.90" is recorded word for word.
4. **`/ecom-price`**: break-even ROAS 1.28, so you can pay up to $38.38 for a
   customer. Buy 2, get 1 free charges $98 and leaves $68.16. An $89 "was"
   price you never charged fails the FTC's rule and is left off the page.
5. **`/ecom-build`** renders Goldhour: its own name, colours, words and
   illustrations. The sweep passes the clean site and fails a 13-word line
   copied from Lumora's homepage. The site stays NOT READY while the Stripe
   links are test links; with live links your yes line is "yes, publish
   goldhour.co".
6. **`/ecom-growth`** on the store's PostHog funnel: 12,840 viewed the
   product, 771 bought. The worst step is checkout to purchase: 73.9% leave,
   2,182 people. The replays show why: shipping appears at checkout. The fix,
   free shipping shown up front, waits in `store/growth/changes.json` for your
   yes. The experiment, 4,200 visitors a version:

   | version | conversion | revenue per visitor | chance to be best |
   | --- | --- | --- | --- |
   | current page | 5.0% | $2.94 | under 0.1% |
   | free shipping | 6.5% | $4.11 | 99.9% |
   | video hero | 5.1% | $3.02 | 0.1% |

   Free shipping makes 39.7% more per visitor. Ship it, and run the loop again
   tomorrow.

Set the daily growth run once, as a scheduled task in your Claude app (or
`/schedule` in Claude Code). A scheduled run has nobody to say yes, so it only
reads and proposes. You approve the changes when you read it.

## The tools

All standard-library Python. The network tools are polite about it: one
honest user agent, a cache, robots.txt, and they stop on "forbidden" or "too
many requests" instead of working around it.

```bash
python3 ecom-scout/scout.py score                         # rank every candidate in store/viral.json
python3 ecom-scout/scout.py inspect https://example.com   # a store's public catalogue, if it has one
python3 ecom-spy/spy.py fetch https://example.com         # offers, pixels, apps from the homepage
python3 ecom-spy/spy.py report <slug>                     # hooks, channels, cadence
python3 ecom-source/source.py compare                     # landed cost and margin, ranked
python3 ecom-source/source.py check                       # trademarks, counterfeits, safety marks
python3 ecom-price/price.py all                           # margin, ROAS, CPA, bundle, compare-at
python3 ecom-build/build.py render                        # your storefront into store/site/
python3 ecom-build/build.py sweep                         # anything copied? fails if so
python3 ecom-copy/copy_lint.py lint store/product.json    # claims you can't back
python3 ecom-ads/ads.py script                            # a 9:16 script and shot list
python3 ecom-growth/growth.py funnel store/growth/posthog-funnel.json
python3 ecom-growth/growth.py experiment store/growth/posthog-experiment.json
python3 ecom-support/support.py draft                     # a reply, never sent
python3 ecom-ship/ship.py late                            # orders that need a nudge
python3 ecom-books/books.py pnl                           # profit and loss by month
```

Each tool's `--help` lists every command.

```bash
python3 -m unittest discover -s tests -v
```

The tests run offline, on small fixtures cut from real public pages and from
the shapes of PostHog's own API responses.

## Fine print

**It rebuilds what a store does, never what it owns.** The product category,
the offer, the page layout, the marketing approach. Not its name, logo, words,
photos or reviews. `/ecom-build` builds only from your own files and its sweep
fails on anything copied.

**Public sources only.** A store's public pages and catalogue, the public ad
libraries, and your own accounts. No logins to anyone else's, no scraping past
a block.

**No counterfeits.** `/ecom-source` refuses branded, trademarked and
licensed-character products and flags missing safety marks for the category.
Safety rules depend on what you sell and where: check them for your product.

**Nothing happens without your yes.** No sample is ordered, no ad goes live,
no site is published, no reply is sent and no refund is made until you type
yes for that exact action. Your yes is recorded word for word. You create
every account and type every password, card and key.

**Honest marketing.** The copy and ads lints check for fake scarcity, fake
countdowns, fake reviews, fake "was" prices, unsupported claims and missing
creator disclosure, against the FTC pages they cite.

**PostHog reads your store, not theirs.** The growth loop runs on your own
visitors. No data yet means no findings, and the skill says so instead of
inventing them. PostHog is free to start; check its pricing for your volume.

**Not financial advice, and not legal advice.** This is software that does arithmetic on
the numbers you give it. Most new stores lose money on their first products.
Fees change: the Stripe rate in the tools (2.9% + 30¢ for US cards) was checked
on 6 December 2026. Check it, and talk to an accountant about sales tax.

Shopify, PostHog, Stripe, Meta, TikTok and Klaviyo are trademarks of their
owners. This project is not affiliated with or endorsed by any of them or by
any store named here.

## Files

```
ecom-scout/    SKILL.md, scout.py, viral.example.json
ecom-spy/      SKILL.md, spy.py, lumora-home.example.html
ecom-source/   SKILL.md, source.py, suppliers.example.json
ecom-build/    SKILL.md, build.py
ecom-growth/   SKILL.md, growth.py, funnel.example.json, experiment.example.json
ecom-price/    SKILL.md, price.py
ecom-copy/     SKILL.md, copy_lint.py
ecom-ads/      SKILL.md, ads.py
ecom-support/  SKILL.md, support.py, macros.example.json
ecom-ship/     SKILL.md, ship.py
ecom-books/    SKILL.md, books.py, config.example.json
tests/         unittest suite + offline fixtures
```

MIT. Made by [Jake Schincariol](https://opusjake.ai).
