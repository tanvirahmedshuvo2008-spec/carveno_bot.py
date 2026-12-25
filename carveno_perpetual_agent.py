def run_slot(cfg: Config, slot: str, state: State, force: bool = False) -> bool:
    if is_paused():
        log.warning("PAUSED: skipping slot=%s", slot)
        return True
    now = datetime.now(DHAKA)
    key = f"{now.date().isoformat()}:{slot}"
    if not force and key in state.data["done"]:
        log.info("already published: %s", key)
        return True
    attempts = state.data["attempts"].get(key, {"n": 0, "last": 0.0})
    if not force:
        if attempts["n"] >= MAX_SLOT_ATTEMPTS:
            log.error("max attempts reached for %s; not retrying today", key)
            return False
        if time.time() < attempts["last"] + SLOT_RETRY_BASE_S * (2 ** attempts["n"]):
            return True  # still inside exponential backoff window

    weekday = now.weekday()
    try:
        ctx = build_context(cfg)
        data, source = generate_post(cfg, slot, weekday, ctx, state)
        tags = PAGE_TAGS if slot == "page" else GROUP_TAGS
        text = enforce_hashtags(str(data["text"]).strip(), tags)
        ref = publish(cfg, slot, text)
    except PermanentError as exc:
        log.error("permanent failure for %s (no retry today): %s", key, exc)
        if not cfg.dry_run:
            state.data["attempts"][key] = {"n": MAX_SLOT_ATTEMPTS, "last": time.time()}
        return False
    except Exception as exc:  # the scheduler must survive any single failure
        log.exception("slot %s failed: %s", key, exc)
        if not cfg.dry_run:
            state.data["attempts"][key] = {"n": attempts["n"] + 1, "last": time.time()}
        return False

    if cfg.dry_run:
        log.info("DRY RUN complete | %s | source=%s | ref=%s | state not updated",
                 key, source, ref)
        return True

    state.data["done"][key] = {"source": source, "ref": ref, "topic": data["topic"],
                               "at": now.isoformat()}
    state.data["attempts"].pop(key, None)
    state.data["hashes"].append(fingerprint(text))
    state.data["recent_topics"].append(data["topic"])
    answer = data.get("answer")
    state.data["pending_quiz"][slot] = (str(answer).strip()
                                        if answer and weekday == QUIZ_WEEKDAY else None)
    state.trim()
    log.info("published | %s | source=%s | ref=%s", key, source, ref)
    return True
