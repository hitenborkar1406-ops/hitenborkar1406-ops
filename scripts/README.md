# Profile card generator

`render_readme_cards.py` draws every SVG in [`../cards`](../cards) from two JSON files and keeps the image URLs and alt text in [`../README.md`](../README.md) in sync. It uses only the Python standard library.

## How a refresh works

1. The workflow ([`refresh-profile-cards.yml`](../.github/workflows/refresh-profile-cards.yml)) downloads the last 365 days of contributions and the metadata for the featured repositories into `data/contributions.json` and `data/repos.json`.
2. `python scripts/render_readme_cards.py` renders the cards, then rewrites each card's `?v=` cache key and `alt` text in the README.
3. The workflow checks that every SVG is well-formed, commits the changes, rebases and pushes.

It runs daily at 02:17 UTC, on manual dispatch, and whenever the workflow, the script or the README changes.

## Run it locally

```bash
python scripts/render_readme_cards.py
```

The script reads whatever is already in `data/`, so it works offline. Preview a card with, for example, `rsvg-convert -w 1000 cards/hero.svg -o hero.png`.

## Where to change things

| To change | Edit |
| --- | --- |
| Colours and theme | the palette constants at the top of `render_readme_cards.py` |
| Featured projects (title, blurb, stack) | `render_repo_cards()` and the `repository_names` list in the workflow |
| Skills | `SKILL_GROUPS` |
| About text | `render_about()` |
| Hero headline and chips | `render_hero()` |
| Achievements tiles | `render_achievements()` |
| Page order, headings, links, plain-text profile | `README.md` directly (they are Markdown, not cards) |

## Adding an icon

Drop the SVG into `assets/icons/brands/` (coloured logos or single-colour glyphs) or `assets/icons/lucide/` (stroke icons), reference it by file name in `SKILL_GROUPS`, and add its source and licence to `assets/icons/NOTICE.md`. Use kind `"brand"` for coloured logos, `"mono"` for single-colour glyphs that should be tinted, and `"lucide"` for stroke icons.
