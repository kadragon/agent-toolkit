"""Apply dispatch routing policy to a human- or model-supplied classification."""

EFFORTS = ("low", "medium", "high", "xhigh", "max", "ultra")
TIERS = ("low", "mid", "top", "writing")
MODELS = {
    "claude": dict(zip(TIERS, ("haiku", "sonnet", "opus", "sonnet"), strict=True)),
    "codex": dict(zip(TIERS, ("luna", "sol", "sol", "terra"), strict=True)),
}
DEFAULT_CLI = {"low": "codex", "mid": "codex", "top": "claude", "writing": "codex"}
LADDERS = {
    "none": (("sol", "medium"), ("sol", "high"), ("opus", "high"), ("opus", "xhigh")),
    "codex": (("sol", "medium"), ("sol", "high"), ("sol", "xhigh")),
    "claude": (("sonnet", "medium"), ("sonnet", "high"), ("opus", "high"), ("opus", "xhigh")),
}
FAMILIES = {model: cli for cli, models in MODELS.items() for model in models.values()}
CAPABILITY = {"low": 0, "writing": 0, "mid": 1, "top": 2}


def effort_rank(effort):
    return EFFORTS.index(effort)


def floor_tier(model, effort):
    if model == "opus" or (model == "sol" and effort_rank(effort) >= effort_rank("xhigh")):
        return "top"
    return "mid" if model in ("sonnet", "sol") else "low"


def phase_floor(args, bias):
    model, effort = args.floor
    if model == "opus":
        return "top", effort, "claude"
    if model == "terra":
        return ("writing", effort, None) if args.tier == "writing" else ("low", "low", None)
    ladder = LADDERS[bias]
    tier = floor_tier(model, effort)
    if (model, effort) not in ladder:
        model, effort = next(
            ((candidate, minimum) for candidate, minimum in ladder
             if CAPABILITY[floor_tier(candidate, minimum)] >= CAPABILITY[tier]
             and effort_rank(minimum) >= effort_rank(effort)),
            (model, effort),
        )
        tier = floor_tier(model, effort)
    # The ladder supplies a minimum capability and effort. A mapped rung does not
    # pin the provider when the new task needs a higher tier.
    return tier, effort, None


def model_cli(model):
    name = model.lower()
    if name.startswith("claude-"):
        return "claude"
    if name.startswith("gpt-"):
        return "codex"
    return FAMILIES.get(name)


def select(args, bias, category, shared_cache_hold):
    tier = args.tier
    effort = args.task_effort
    floor_cli = None
    if args.floor:
        floor, minimum, floor_cli = phase_floor(args, bias)
        if CAPABILITY[floor] > CAPABILITY[tier]:
            tier = floor
        effort = max(effort, minimum, key=effort_rank)
    if tier != "writing" and effort == "xhigh":
        tier = "top"

    pinned_cli = model_cli(args.model) if args.model else None
    if args.cli and pinned_cli and args.cli != pinned_cli:
        raise SystemExit(f"model {args.model!r} belongs to {pinned_cli}, not {args.cli}")
    if args.model and not (args.cli or pinned_cli):
        raise SystemExit("supply --cli when pinning an unrecognized model")

    preferred = bias if bias != "none" else DEFAULT_CLI[tier]
    if category == shared_cache_hold or (bias == "codex" and tier == "top" and category):
        preferred = "claude"
    cli = args.cli or pinned_cli or floor_cli or preferred
    if args.reserved_wave:
        if (args.cli or pinned_cli or floor_cli or category == shared_cache_hold) and cli != "codex":
            raise SystemExit("reserved queue waves require a Codex route")
        cli = "codex"

    model = args.model or MODELS[cli][tier]
    # The classified effort can rise across phases. Apply the model's normal
    # minimum afterward, unless the user explicitly chose an effort.
    words = model.lower().split("-")
    minimum = "low" if args.short_lookup else "medium"
    if "luna" in words:
        minimum = "medium" if args.short_lookup else "high"
    elif "haiku" not in words:
        minimum = "medium"
    effort = args.effort or max(effort, minimum, key=effort_rank)
    if "luna" in words and effort == "ultra":
        raise SystemExit("luna does not support ultra effort")
    return cli, model, effort
