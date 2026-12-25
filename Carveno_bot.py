name: carveno-bot

on:
  schedule:
    - cron: "0 3 * * *"     # 03:00 UTC = 09:00 Asia/Dhaka (page)
    - cron: "0 13 * * *"    # 13:00 UTC = 19:00 Asia/Dhaka (group)
  workflow_dispatch:
    inputs:
      slot:
        description: "Channel to run"
        required: true
        default: "page"
        type: choice
        options: [page, group]
      force:
        description: "Ignore done/attempt guards (use for tests)"
        required: false
        default: false
        type: boolean

permissions:
  contents: write

concurrency:
  group: carveno-bot
  cancel-in-progress: false

jobs:
  post:
    runs-on: ubuntu-latest
    timeout-minutes: 15
    env:
      LLM_PROVIDER: ${{ vars.LLM_PROVIDER || 'openai' }}
      OPENAI_API_KEY: ${{ secrets.OPENAI_API_KEY }}
      OPENAI_MODEL: ${{ vars.OPENAI_MODEL || 'gpt-4o-mini' }}
      ANTHROPIC_API_KEY: ${{ secrets.ANTHROPIC_API_KEY }}
      ANTHROPIC_MODEL: ${{ vars.ANTHROPIC_MODEL || 'claude-3-5-haiku-latest' }}
      GRAPH_API_VERSION: ${{ vars.GRAPH_API_VERSION || 'v20.0' }}
      FB_PAGE_ID: ${{ secrets.FB_PAGE_ID }}
      FB_PAGE_ACCESS_TOKEN: ${{ secrets.FB_PAGE_ACCESS_TOKEN }}
      FB_GROUP_ID: ${{ secrets.FB_GROUP_ID }}
      FB_GROUP_ACCESS_TOKEN: ${{ secrets.FB_GROUP_ACCESS_TOKEN }}
      GROUP_PUBLISH_ENABLED: ${{ vars.GROUP_PUBLISH_ENABLED || 'false' }}
      DRY_RUN: ${{ vars.DRY_RUN || 'true' }}
      CARVENO_PAUSED: ${{ vars.CARVENO_PAUSED || '0' }}
      NEWS_FEEDS: ${{ vars.NEWS_FEEDS }}
      PAGE_TIME: "09:00"
      GROUP_TIME: "19:00"
    steps:
      - name: Checkout
        uses: actions/checkout@v4

      - name: Set up Python
        uses: actions/setup-python@v5
        with:
          python-version: "3.12"
          cache: pip

      - name: Install dependencies
        run: pip install -r requirements.txt

      - name: Resolve channel slot
        id: slot
        env:
          EVENT: ${{ github.event_name }}
          CRON: ${{ github.event.schedule }}
          INPUT_SLOT: ${{ inputs.slot }}
        run: |
          if [ "$EVENT" = "workflow_dispatch" ]; then
            echo "slot=$INPUT_SLOT" >> "$GITHUB_OUTPUT"
          elif [ "$CRON" = "0 3 * * *" ]; then
            echo "slot=page" >> "$GITHUB_OUTPUT"
          else
            echo "slot=group" >> "$GITHUB_OUTPUT"
          fi

      - name: Run agent
        env:
          SLOT: ${{ steps.slot.outputs.slot }}
          FORCE_RUN: ${{ inputs.force }}
        run: |
          EXTRA=""
          if [ "$FORCE_RUN" = "true" ]; then EXTRA="--force"; fi
          python carveno_perpetual_agent.py --mode once --slot "$SLOT" $EXTRA

      - name: Persist state and outbox
        if: always()
        run: |
          mkdir -p state outbox
          git config user.name "carveno-bot"
          git config user.email "carveno-bot@users.noreply.github.com"
          git add -A state outbox
          if git diff --cached --quiet; then
            echo "No state changes to commit."
          else
            git commit -m "chore(state): update run state [skip ci]"
            git pull --rebase origin "${GITHUB_REF_NAME}"
            git push origin "HEAD:${GITHUB_REF_NAME}"
          fi
