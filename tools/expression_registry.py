#!/usr/bin/env python3
"""Expression registry: 26 part keys -> 31 VRM expressions (data layer).

Design (2026-12-13, P0): expressions are composed from per-part keys
(eye 12 + mouth 9 + brow 5 = 26 keys) instead of one morph per
expression, so an emotion is eye key + mouth key + brow key and parts
can be authored/fitted independently (P1 fills the deformation fields;
this module is the skeleton they plug into).

31 expressions = 13 VRM presets (5 emotions + 5 mouth + blink x3)
+ 18 customs.  LookAt presets (lookUp/Down/Left/Right) and neutral are
not morph-driven (lookAt is bone-type in our export) and are listed
separately for completeness.

Binding rule: an expression is exported only when *every* key it needs
has a shape key on the mesh; otherwise it is skipped and reported.
That keeps a half-authored key set from producing half-broken
expressions (e.g. happy with fully-closed blink eyes).

Override discipline: an expression that moves the eyes blocks blink
and lookAt; one that moves the mouth blocks lip-sync mouth presets.
Values are VRM 1.0 override strings: "none" / "block" / "blend".

Currently authored keys (morph_export_gen.py): blink_L, blink_R,
aa, ih, ou, ee, oh.  Exported today: blink, blinkLeft, blinkRight,
aa, ih, ou, ee, oh + custom winkLeft/winkRight.  Everything else
activates automatically when its keys land in P1.

0 Tripo credits; pure data, no Blender dependency (unit-testable).
"""

# ---------------------------------------------------------------------------
# 26 part keys.  Each key names the shape key that will carry its
# deformation.  Eye/brow keys are per-side so wink/asymmetry works.
# ---------------------------------------------------------------------------

KEYS = {
    # eye (12)
    "blink_L":     {"part": "eye", "shape_key": "blinkLeft"},
    "blink_R":     {"part": "eye", "shape_key": "blinkRight"},
    "happy_L":     {"part": "eye", "shape_key": "eyeHappyLeft"},
    "happy_R":     {"part": "eye", "shape_key": "eyeHappyRight"},
    "angry_L":     {"part": "eye", "shape_key": "eyeAngryLeft"},
    "angry_R":     {"part": "eye", "shape_key": "eyeAngryRight"},
    "sad_L":       {"part": "eye", "shape_key": "eyeSadLeft"},
    "sad_R":       {"part": "eye", "shape_key": "eyeSadRight"},
    "surprised_L": {"part": "eye", "shape_key": "eyeSurprisedLeft"},
    "surprised_R": {"part": "eye", "shape_key": "eyeSurprisedRight"},
    "relaxed_L":   {"part": "eye", "shape_key": "eyeRelaxedLeft"},
    "relaxed_R":   {"part": "eye", "shape_key": "eyeRelaxedRight"},
    # mouth (9)
    "aa":    {"part": "mouth", "shape_key": "aa"},
    "ih":    {"part": "mouth", "shape_key": "ih"},
    "ou":    {"part": "mouth", "shape_key": "ou"},
    "ee":    {"part": "mouth", "shape_key": "ee"},
    "oh":    {"part": "mouth", "shape_key": "oh"},
    "smile": {"part": "mouth", "shape_key": "mouthSmile"},
    "grin":  {"part": "mouth", "shape_key": "mouthGrin"},
    "frown": {"part": "mouth", "shape_key": "mouthFrown"},
    "pout":  {"part": "mouth", "shape_key": "mouthPout"},
    # brow (5)
    "brow_up_L":   {"part": "brow", "shape_key": "browUpLeft"},
    "brow_up_R":   {"part": "brow", "shape_key": "browUpRight"},
    "brow_down_L": {"part": "brow", "shape_key": "browDownLeft"},
    "brow_down_R": {"part": "brow", "shape_key": "browDownRight"},
    "brow_sad":    {"part": "brow", "shape_key": "browSad"},
}

assert len(KEYS) == 26, len(KEYS)


def _emotion(eye, mouth, brow):
    """Emotion preset = eye pair + mouth + brow, all at weight 1.

    ``brow`` is a brow stem ("brow_up" / "brow_down", expanded to the
    per-side keys) or the single "brow_sad" key.
    """
    keys = {f"{eye}_L": 1.0, f"{eye}_R": 1.0, mouth: 1.0}
    if brow == "brow_sad":
        keys["brow_sad"] = 1.0
    else:
        keys[f"{brow}_L"] = 1.0
        keys[f"{brow}_R"] = 1.0
    return {
        "keys": keys,
        "override_blink": "block",
        "override_look_at": "block",
        "override_mouth": "block",
    }


# ---------------------------------------------------------------------------
# 31 expressions: 13 presets + 18 customs.
# "preset" names are VRM 1.0 preset names; customs are our own names.
# ---------------------------------------------------------------------------

EXPRESSIONS = {
    # --- presets: emotions (eye + mouth + brow) ---
    "happy":     {"preset": True, **_emotion("happy", "grin", "brow_up")},
    "angry":     {"preset": True, **_emotion("angry", "frown", "brow_down")},
    "sad":       {"preset": True, **_emotion("sad", "frown", "brow_sad")},
    "relaxed":   {"preset": True, **_emotion("relaxed", "smile", "brow_up")},
    "surprised": {"preset": True,
                  **_emotion("surprised", "oh", "brow_up")},
    # --- presets: mouth (lip-sync; no overrides) ---
    "aa": {"preset": True, "keys": {"aa": 1.0}},
    "ih": {"preset": True, "keys": {"ih": 1.0}},
    "ou": {"preset": True, "keys": {"ou": 1.0}},
    "ee": {"preset": True, "keys": {"ee": 1.0}},
    "oh": {"preset": True, "keys": {"oh": 1.0}},
    # --- presets: blink ---
    "blink":      {"preset": True,
                   "keys": {"blink_L": 1.0, "blink_R": 1.0}},
    "blinkLeft":  {"preset": True, "keys": {"blink_L": 1.0}},
    "blinkRight": {"preset": True, "keys": {"blink_R": 1.0}},
    # --- customs (18) ---
    "winkLeft":  {"preset": False, "keys": {"blink_L": 1.0},
                  "override_blink": "block"},
    "winkRight": {"preset": False, "keys": {"blink_R": 1.0},
                  "override_blink": "block"},
    "smile":     {"preset": False, "keys": {"smile": 1.0},
                  "override_mouth": "block"},
    "grin":      {"preset": False,
                  "keys": {"happy_L": 1.0, "happy_R": 1.0, "grin": 1.0},
                  "override_blink": "block", "override_look_at": "block",
                  "override_mouth": "block"},
    "pout":      {"preset": False,
                  "keys": {"angry_L": 0.6, "angry_R": 0.6, "pout": 1.0,
                           "brow_down_L": 0.6, "brow_down_R": 0.6},
                  "override_blink": "block", "override_look_at": "block",
                  "override_mouth": "block"},
    "frown":     {"preset": False, "keys": {"frown": 1.0},
                  "override_mouth": "block"},
    "eyeHappy":  {"preset": False,
                  "keys": {"happy_L": 1.0, "happy_R": 1.0},
                  "override_blink": "block", "override_look_at": "block"},
    "eyeAngry":  {"preset": False,
                  "keys": {"angry_L": 1.0, "angry_R": 1.0,
                           "brow_down_L": 1.0, "brow_down_R": 1.0},
                  "override_blink": "block", "override_look_at": "block"},
    "eyeSad":    {"preset": False,
                  "keys": {"sad_L": 1.0, "sad_R": 1.0, "brow_sad": 1.0},
                  "override_blink": "block", "override_look_at": "block"},
    "eyeSurprised": {"preset": False,
                     "keys": {"surprised_L": 1.0, "surprised_R": 1.0,
                              "brow_up_L": 1.0, "brow_up_R": 1.0},
                     "override_blink": "block",
                     "override_look_at": "block"},
    "browUp":    {"preset": False,
                  "keys": {"brow_up_L": 1.0, "brow_up_R": 1.0}},
    "browDown":  {"preset": False,
                  "keys": {"brow_down_L": 1.0, "brow_down_R": 1.0}},
    "browSad":   {"preset": False, "keys": {"brow_sad": 1.0}},
    "halfBlink": {"preset": False,
                  "keys": {"blink_L": 0.5, "blink_R": 0.5}},
    "sleepy":    {"preset": False,
                  "keys": {"relaxed_L": 1.0, "relaxed_R": 1.0,
                           "blink_L": 0.4, "blink_R": 0.4},
                  "override_blink": "blend", "override_look_at": "block"},
    "excited":   {"preset": False,
                  "keys": {"surprised_L": 1.0, "surprised_R": 1.0,
                           "grin": 1.0, "brow_up_L": 1.0,
                           "brow_up_R": 1.0},
                  "override_blink": "block", "override_look_at": "block",
                  "override_mouth": "block"},
    "shy":       {"preset": False,
                  "keys": {"sad_L": 0.5, "sad_R": 0.5, "smile": 0.7,
                           "brow_sad": 0.5},
                  "override_blink": "blend", "override_look_at": "block",
                  "override_mouth": "block"},
    "serious":   {"preset": False,
                  "keys": {"angry_L": 0.5, "angry_R": 0.5, "frown": 0.4,
                           "brow_down_L": 0.7, "brow_down_R": 0.7},
                  "override_blink": "blend", "override_look_at": "block",
                  "override_mouth": "block"},
}

assert len(EXPRESSIONS) == 31, len(EXPRESSIONS)
assert sum(1 for e in EXPRESSIONS.values() if e["preset"]) == 13
assert sum(1 for e in EXPRESSIONS.values() if not e["preset"]) == 18

# VRM 1.0 presets that are not morph-driven in our export (lookAt bone
# type; neutral is the rest face).  Listed so audits can account for
# every preset name.
NON_MORPH_PRESETS = ["neutral", "lookUp", "lookDown", "lookLeft",
                     "lookRight"]

# Keys morph_export_gen.py authors today.
AUTHORED_KEYS = ["blink_L", "blink_R", "aa", "ih", "ou", "ee", "oh"]


def binding_plan(available_shape_keys):
    """Plan expression binds for a mesh's shape keys.

    Returns (plan, skipped): plan is a list of dicts
    {name, preset, binds: [(shape_key, weight)], override_*} for every
    expression whose keys are all available; skipped lists
    (name, [missing keys]) for the rest.
    """
    available = set(available_shape_keys)
    plan, skipped = [], []
    for name, expr in EXPRESSIONS.items():
        missing = [k for k in expr["keys"]
                   if KEYS[k]["shape_key"] not in available]
        if missing:
            skipped.append((name, missing))
            continue
        plan.append({
            "name": name,
            "preset": expr["preset"],
            "binds": [(KEYS[k]["shape_key"], w)
                      for k, w in expr["keys"].items()],
            "override_blink": expr.get("override_blink", "none"),
            "override_look_at": expr.get("override_look_at", "none"),
            "override_mouth": expr.get("override_mouth", "none"),
        })
    return plan, skipped


if __name__ == "__main__":
    authored = [KEYS[k]["shape_key"] for k in AUTHORED_KEYS]
    plan, skipped = binding_plan(authored)
    print(f"keys: {len(KEYS)} (eye "
          f"{sum(1 for v in KEYS.values() if v['part'] == 'eye')} + mouth "
          f"{sum(1 for v in KEYS.values() if v['part'] == 'mouth')} + brow "
          f"{sum(1 for v in KEYS.values() if v['part'] == 'brow')})")
    print(f"expressions: {len(EXPRESSIONS)} "
          f"(13 preset + 18 custom), authored keys: {AUTHORED_KEYS}")
    print("exported now:", [p["name"] for p in plan])
    print("skipped (missing keys):", [s[0] for s in skipped])
