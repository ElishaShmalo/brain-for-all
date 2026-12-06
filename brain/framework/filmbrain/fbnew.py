#!/usr/bin/env python
"""
Start a new film. Writes a working project you can render immediately and then
edit down to what you actually want.

  python3 fbnew.py "the brain explained" --kind lecture --minutes 6
  cd ~/films/the_brain_explained
  python3 build.py

(On Windows the command is python.)

The point is that the scaffold RENDERS before you have written anything. A
project that only works once it is finished gives you no feedback until the end;
this one gives you a watchable three-beat film in a few minutes and everything
after that is editing.
"""
import argparse, hashlib, os, re, sys, textwrap

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from fbplan import KINDS, classify

FILMS = os.path.expanduser(r"~/films")
PY = "python" if os.name == "nt" else "python3"

BUILD = '''#!/usr/bin/env python
"""
{title}

Built on the one rule that holds: record first, cut the picture to the words.
Every beat is narrated, its REAL duration measured, and its visual rendered to
exactly that length. Nothing is ever told how long it takes.

  {py} build.py                 # render the whole thing
  {py} build.py --voice clone   # use a cloned voice instead of kokoro

Without the narration engines (~/narration_lab, ~/audiobook) it narrates
silence of about the length the words would take, and says so, so the
picture can still be checked.

Edit BEATS below. A changed sentence rebuilds only its own beat.
"""
import argparse, os, subprocess, sys

FB = r"{fb}"
sys.path.insert(0, os.path.join(FB, "pipeline"))
from beatfilm import Film
import visuals as V

NL = os.path.expanduser(r"~//narration_lab")
HERE = os.path.dirname(os.path.abspath(__file__))
CNW = (0x08000000 if os.name == "nt" else 0)


def venv_python(root):
    """A venv's interpreter: Scripts/python.exe on Windows, bin/python elsewhere."""
    for parts in (("Scripts", "python.exe"), ("bin", "python")):
        p = os.path.join(root, "venv", *parts)
        if os.path.exists(p):
            return p
    return None


AB_PY = venv_python(os.path.expanduser(r"~//audiobook"))
NL_PY = venv_python(NL)


def silent(why):
    """No narration engine here: silence of about the length the words would
    take (2.5 words a second), so the scaffold still renders and the picture
    can be checked. Not a voice; nothing is substituted for one."""
    print("NO VOICE: " + why + ". Narrating SILENCE at about 2.5 words a second.")
    import numpy as np
    import soundfile as sf
    def n(text, path):
        sec = max(1.0, len(text.split()) / 2.5)
        sf.write(path, np.zeros(int(sec * 24000), dtype=np.float32), 24000)
    n.spec = ("silent", 2.5, 24000)
    return n


def kokoro(voice="bm_lewis", speed=0.90):
    """0.90 rather than 0.95: measured, the slower end has better pause
    structure and the words-per-minute depends on the text as much as the dial."""
    eng = os.path.join(NL, "engines", "eng_kokoro_onnx.py")
    if not AB_PY or not os.path.exists(eng):
        return silent("kokoro needs ~/audiobook/venv and " + eng)
    def n(text, path):
        tf = path + ".txt"
        open(tf, "w", encoding="utf-8").write(text)
        subprocess.run([AB_PY, eng, "--text", tf, "--out", path, "--voice", voice,
                        "--speed", str(speed), "--threads", "3"],
                       creationflags=CNW, capture_output=True)
        os.path.exists(tf) and os.remove(tf)
    n.spec = ("kokoro", voice, speed)
    return n


def clone(ref=None, exaggeration=0.45, cfg=0.40):
    """Cloned from a public-domain reader. MIT weights, so the output is yours."""
    eng = os.path.join(NL, "engines", "eng_chatterbox.py")
    ref = ref or os.path.join(NL, "refs", "prompts", "deep_rojyoo.wav")
    if not NL_PY or not os.path.exists(eng) or not os.path.exists(ref):
        return silent("the cloned voice needs ~/narration_lab/venv, " + eng + " and " + ref)
    def n(text, path):
        tf = path + ".txt"
        open(tf, "w", encoding="utf-8").write(text)
        subprocess.run([NL_PY, eng, "--text", tf, "--out", path, "--ref", ref,
                        "--exaggeration", str(exaggeration), "--cfg", str(cfg),
                        "--per-sentence"],
                       creationflags=CNW, capture_output=True,
                       env={{**os.environ, "CUDA_VISIBLE_DEVICES": "0"}})
        os.path.exists(tf) and os.remove(tf)
    n.spec = ("clone", ref, exaggeration, cfg)
    return n


# ---------------------------------------------------------------- the film
# Each beat: the narration, the visual, and the pause after it.
# Write for the EAR: one idea a sentence, subject early, nothing that needs
# reading twice. Read every line aloud before you keep it.
BEATS = [
{beats}
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--voice", default="kokoro", choices=["kokoro", "clone"])
    ap.add_argument("--ref", default=None)
    a = ap.parse_args()
    nar = clone(a.ref) if a.voice == "clone" else kokoro()
    f = Film(os.path.join(HERE, "out"), width=1920, height=1080, fps=30, narrator=nar)
    for text, visual, pause in BEATS:
        f.beat(text, visual, pause=pause)
    print("narrating and MEASURING ...")
    f.narrate()
    print("cutting the picture to those measured seconds ...")
    f.render_visuals()
    f.assemble(name="{slug}.mp4")


if __name__ == "__main__":
    main()
'''

README = '''# {title}

    {py} build.py                 render it
    {py} build.py --voice clone   with the cloned voice instead

The shape this kind of piece usually wants:

{shape}

{note}

Before you call it finished, run the checklist:

    {py} "{fb}/fbplan.py" "{want}" --minutes {minutes}
    {py} "{fb}/filmbrain.py" recall "<whatever is bothering you about it>"

and then actually watch it: a contact sheet of every shot, once through at
speed with no notes, and once on a phone.
'''


def slugify(s):
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")[:60]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("want")
    ap.add_argument("--kind", default=None)
    ap.add_argument("--minutes", type=float, default=6.0)
    ap.add_argument("--where", default=FILMS)
    a = ap.parse_args()

    kind = a.kind or classify(a.want)[0] or "lecture"
    spec = KINDS.get(kind, KINDS["lecture"])
    # a title with no Latin letters or digits slugs to nothing; name it by a hash
    # rather than writing the project into the films folder itself
    slug = slugify(a.want) or "film_" + hashlib.sha1(a.want.encode("utf-8")).hexdigest()[:8]
    proj = os.path.join(a.where, slug)
    os.makedirs(proj, exist_ok=True)
    os.makedirs(os.path.join(proj, "assets"), exist_ok=True)

    # one starter beat per step of the shape, so it renders immediately
    lines = []
    steps = spec["shape"]
    for i, step in enumerate(steps):
        title = step.split(" - ")[0][:44]
        text = ("Placeholder for: " + step + ". Replace this sentence with what "
                "you actually want to say here, and the picture will follow it.")
        vis = ('V.card("{}", "beat {} of {}")'.format(
            title.replace('"', "'"), i + 1, len(steps)))
        lines.append('    ("{}",\n     {}, 0.8),'.format(text.replace('"', "'"), vis))

    build = BUILD.format(title=a.want, fb=HERE, slug=slug, beats="\n".join(lines), py=PY)
    open(os.path.join(proj, "build.py"), "w", encoding="utf-8").write(build)

    shape = "\n".join("{}. {}".format(i + 1, s) for i, s in enumerate(steps))
    open(os.path.join(proj, "README.md"), "w", encoding="utf-8").write(
        README.format(title=a.want, shape=shape, note=spec.get("note", ""),
                      fb=HERE.replace("\\", "/"), want=a.want, minutes=int(a.minutes), py=PY))

    print("created " + proj)
    print()
    print("  cd " + proj)
    print("  " + PY + " build.py")
    print()
    print("It renders as it stands - {} placeholder beats - so you get a watchable".format(
        len(steps)))
    print("film before you have written anything, and everything after is editing.")


if __name__ == "__main__":
    main()
