"""Build a MIRROR daily clip (1080x1920, 30 fps, 18s, one question) from the /daily.json brief.

usage: python3 make_clip.py brief.json OUTDIR             -> OUTDIR/MIRROR_<date>.mp4
       python3 make_clip.py brief.json OUTDIR --preview   -> a few full-size PNG frames only
       python3 make_clip.py brief.json --pick             -> print which question would be used
Picks the most split question (smallest 1st/2nd gap) among those with 10+ votes.
--pick needs only number, totalVotes, forming and each choice's percent/won (no question text).
Needs: ffmpeg, Pillow, numpy, fontTools (optional), and the Silkscreen + Poppins TTF fonts.
"""
import os, sys, json, subprocess, wave, random
import numpy as np
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
W, H, FPS = 1080, 1920, 30
BG, CREAM, LIME = (17, 17, 17), (240, 236, 225), (212, 255, 58)
DIM, CARD, EDGE = (120, 118, 110), (30, 30, 28), (60, 60, 56)
PIX = os.path.join(HERE, "Silkscreen-700.ttf")
POP = os.environ.get("POPPINS", "/usr/share/fonts/truetype/google-fonts/Poppins-Bold.ttf")
if not os.path.exists(POP):
    POP = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
POPM = POP.replace("Bold", "Medium") if "Poppins" in POP else POP

# Phone safe area: app buttons sit on the right and captions cover the bottom.
X0, X1 = 80, 960
CX = (X0 + X1) // 2
CARD_Y, CARD_H, CARD_STEP = 870, 150, 163
MIN_VOTES = 10
HOOK, THINK, REVEAL, TWIST, TOTAL = 0.0, 2.0, 9.0, 14.0, 18.0
FLASH = REVEAL + 1.2
SR = 44100


def pick(b):
    """Most split question: smallest gap between 1st and 2nd; ties go to more votes."""
    qs = [q for q in b["questions"] if q.get("totalVotes", 0) >= MIN_VOTES and not q.get("forming")]
    if not qs:
        raise SystemExit("no question has %d+ votes" % MIN_VOTES)
    def key(q):
        p = sorted((c["percent"] for c in q["choices"]), reverse=True)
        return (p[0] - p[1], -q["totalVotes"], q["number"])
    return min(qs, key=key)


def clean(s):
    for a, b in (("\u2019", "'"), ("\u2018", "'"), ("\u201c", '"'), ("\u201d", '"'),
                 ("\u2014", " - "), ("\u2013", "-"), ("\u2026", "...")):
        s = s.replace(a, b)
    return " ".join(s.split())


def F(sz, kind="pop"):
    return ImageFont.truetype({"pop": POP, "popm": POPM, "pix": PIX}[kind], sz)


def ease(x):
    x = max(0, min(1, x)); return 1 - (1 - x) ** 3


def tc(d, y, s, f, fill):
    d.text((CX - d.textlength(s, font=f) / 2, y), s, font=f, fill=fill)


def wrap(d, s, f, maxw):
    out, cur = [], ""
    for w in s.split():
        t = (cur + " " + w).strip()
        if not cur or d.textlength(t, font=f) <= maxw: cur = t
        else: out.append(cur); cur = w
    return out + [cur]


def block(d, s, kind, size, minsize, maxw, maxh, lead):
    """Largest font at which s wraps inside maxw x maxh. Fails rather than cutting text off."""
    while size >= minsize:
        f = F(size, kind); lines = wrap(d, s, f, maxw); lh = int(size * lead)
        if len(lines) * lh <= maxh and all(d.textlength(l, font=f) <= maxw for l in lines):
            return f, lines, lh
        size -= 2
    raise SystemExit("text does not fit on screen: " + s)


def pix_or_pop(s):
    try:
        from fontTools.ttLib import TTFont
        cmap = TTFont(PIX).getBestCmap()
        return "pix" if all(ord(c) in cmap for c in s) else "pop"
    except ImportError:
        return "pix" if s.isascii() else "pop"


class Clip:
    def __init__(self, brief):
        self.brief = brief
        self.q = pick(brief)
        self.question = clean(self.q["question"])
        self.choices = self.q["choices"]
        self.texts = [clean(c["text"]) for c in self.choices]
        self.pct = [c["percent"] for c in self.choices]
        self.win = [i for i, c in enumerate(self.choices) if c["won"]]
        if not self.win:
            raise SystemExit("picked question has no winner")
        self.scale = max(40, int(-(-max(self.pct) // 10) * 10))
        self.bg = Image.new("RGB", (W, H), BG)
        d = ImageDraw.Draw(self.bg)
        for gx in range(60, W, 120):
            for gy in range(60, H, 120): d.rectangle([gx, gy, gx + 4, gy + 4], fill=(26, 26, 24))

    # ---------- drawing ----------
    def question_text(self, d):
        f, lines, lh = block(d, self.question, pix_or_pop(self.question), 84, 40, X1 - X0, 460, 1.3)
        y = 220 + (460 - len(lines) * lh) // 2
        for ln in lines:
            tc(d, y, ln, f, CREAM); y += lh

    def card(self, d, i, reveal=0.0, state="idle"):
        """state: idle | win (outline) | flash (solid lime) | lose"""
        y = CARD_Y + i * CARD_STEP
        solid = state == "flash"
        fill = LIME if solid else CARD
        edge = LIME if state in ("win", "flash") else EDGE
        col = BG if solid else DIM if state == "lose" else CREAM
        acc = BG if solid else LIME if state == "win" else col
        d.rectangle([X0, y, X1, y + CARD_H], fill=fill, outline=edge, width=6 if state == "win" else 3)
        if reveal > 0:
            fw = int((X1 - X0 - 16) * self.pct[i] / self.scale * reveal)
            if fw > 0:
                bar = BG if solid else LIME if state == "win" else (90, 88, 80)
                d.rectangle([X0 + 8, y + CARD_H - 24, X0 + 8 + fw, y + CARD_H - 10], fill=bar)
        d.text((X0 + 30, y + 38), "ABCD"[i], font=F(58, "pix"), fill=acc)
        f, lines, lh = block(d, self.texts[i], "popm", 44, 30, X1 - X0 - 120 - 200, 112, 1.2)
        ty = y + (CARD_H - 20 - len(lines) * lh) // 2 + 4
        for ln in lines:
            d.text((X0 + 112, ty), ln, font=f, fill=col); ty += lh
        if reveal > 0:
            s = "%d%%" % int(round(self.pct[i] * reveal)); nf = F(50, "pop")
            d.text((X1 - 26 - d.textlength(s, font=nf), y + 34), s, font=nf, fill=acc)

    def frame(self, t):
        im = self.bg.copy(); d = ImageDraw.Draw(im)
        d.rectangle([X0, 170, X1, 178], fill=(46, 46, 42))
        d.rectangle([X0, 170, X0 + (X1 - X0) * min(1, t / TOTAL), 178], fill=LIME)
        if t >= TWIST:
            self.twist(d, t - TWIST)
            return im
        self.question_text(d)
        if t < THINK:
            tc(d, 700, "Most people pick the same one.", F(48, "popm"), CREAM)
            tc(d, 764, "Which?", F(60), LIME)
            for i in range(4): self.card(d, i)
        elif t < REVEAL:
            left = int(REVEAL - t - 1e-6) + 1
            k = 1 - ease((t % 1.0) * 3)
            size = int(110 + 24 * k)
            tc(d, 690 + (134 - size) // 2, str(left), F(size, "pix"), LIME)
            d.rectangle([CX - 200, 836, CX + 200, 846], fill=(46, 46, 42))
            frac = (REVEAL - t) / (REVEAL - THINK)
            d.rectangle([CX - 200, 836, CX - 200 + 400 * frac, 846], fill=LIME)
            for i in range(4): self.card(d, i)
        else:
            r, done = ease((t - REVEAL) / (FLASH - REVEAL)), t >= FLASH
            tc(d, 750, "THE CROWD SAID", F(50, "pix"), LIME)
            on = done and (t - FLASH < 1.5) and int((t - FLASH) / 0.25) % 2 == 0
            for i in range(4):
                state = "idle" if not done else ("flash" if on else "win") if i in self.win else "lose"
                self.card(d, i, reveal=r, state=state)
        return im

    def stat(self):
        """(big line, line under it, extra line) built only from this question's real numbers."""
        p = self.pct[self.win[0]]
        if len(self.win) > 1:
            return "TIE", "%d answers at %d%% each" % (len(self.win), p), "The crowd could not decide."
        votes = sorted((round(x * self.q["totalVotes"] / 100) for x in self.pct), reverse=True)
        margin = votes[0] - votes[1]
        extra = "It won by just %d vote%s." % (margin, "" if margin == 1 else "s") if 0 < margin <= 2 else ""
        return "%d%%" % p, "GOT THIS RIGHT", extra

    def twist(self, d, t):
        big, under, extra = self.stat()
        off = int((1 - ease(t / 0.3)) * 40)
        if big != "TIE" and self.pct[self.win[0]] < 60:
            tc(d, 360 + off, "ONLY", F(100, "pix"), CREAM)
        tc(d, 490 + off, big, F(250, "pop"), LIME)
        f, lines, lh = block(d, under, "pop", 80, 40, X1 - X0, 120, 1.2)
        tc(d, 820 + off, lines[0], f, CREAM)
        if extra:
            tc(d, 950 + off, extra, F(50, "popm"), CREAM)
        if t >= 0.8:
            d.rectangle([X0, 1100, X1, 1450], fill=LIME)
            tc(d, 1140, "Play today's 7 at", F(64, "pop"), BG)
            f, lines, _ = block(d, "mirror.vednt.com", "pop", 90, 50, X1 - X0 - 60, 130, 1.2)
            tc(d, 1280, lines[0], f, BG)

def music(brief, total):
    """Original royalty-free lofi loop: warm electric-piano 7th chords, swung brushed hats, vinyl crackle. 76 BPM."""
    n_tot = int(SR * total); m = np.zeros(n_tot)
    import zlib
    R = np.random.RandomState(zlib.crc32(str(brief["date"]).encode()))   # new vibe every day, same for a given date
    beat = 60.0 / R.randint(68, 84)
    shift = int(R.randint(-3, 4))                                        # key change
    PROGS = [[[57,60,64,67],[62,65,69,72],[55,59,62,65],[60,64,67,71]],  # Am7 Dm7 G7 Cmaj7
             [[53,57,60,64],[52,55,59,62],[50,53,57,60],[55,59,62,65]],  # Fmaj7 Em7 Dm7 G7
             [[60,64,67,71],[57,60,64,67],[62,65,69,72],[55,59,62,65]],  # Cmaj7 Am7 Dm7 G7
             [[62,65,69,72],[55,58,62,65],[58,62,65,69],[57,61,64,67]],  # Dm7 Gm7 Bbmaj7 A7
             [[57,60,64,67],[53,57,60,64],[60,64,67,71],[55,59,62,65]]]  # Am7 Fmaj7 Cmaj7 G7
    chords = [[n + shift for n in c] for c in PROGS[R.randint(len(PROGS))]]
    hat_amt = R.choice([0.6, 1.0, 1.3]); crackle = R.choice([8, 14, 22]); upper = R.randint(0, 4)
    mf = lambda midi: 440.0 * 2 ** ((midi - 69) / 12)
    def add(t0, arr, vol):
        i = int(t0 * SR)
        if i >= n_tot: return
        j = min(n_tot, i + len(arr)); m[i:j] += arr[:j - i] * vol
    def keys(f, dur):
        n = int(dur * SR); t = np.arange(n) / SR
        w = np.sin(2*np.pi*f*t) + 0.30*np.sin(2*np.pi*2*f*t)*np.exp(-4*t) + 0.12*np.sin(2*np.pi*3*f*t)*np.exp(-7*t)
        w *= (1 + 0.12*np.sin(2*np.pi*4.5*t))                      # gentle tremolo
        return w * np.minimum(1, t/0.015) * np.exp(-t*2.2)
    bar = beat * 4
    for bi in range(int(total / bar) + 1):
        t0 = bi * bar
        for j, n_ in enumerate(chords[bi % 4]):
            add(t0 + j * 0.018, keys(mf(n_), bar * 0.95), 0.05)       # soft rolled chord
        add(t0 + beat * (1.5, 2.5, 3.0, 0.5)[upper], keys(mf(chords[bi % 4][(bi + upper) % 4] + 12), beat * 1.5), 0.03)   # little upper note
        for k in range(8):                                             # swung brushed hats
            th = t0 + k * beat / 2 + (beat / 6 if k % 2 else 0)
            hl = int(0.05 * SR)
            hat = np.random.RandomState(bi * 8 + k).rand(hl) * 2 - 1
            add(th, hat * np.exp(-np.arange(hl) / SR * 70), (0.018 if k % 2 else 0.028) * hat_amt)
    rs = np.random.RandomState(7)                                      # vinyl crackle
    for _ in range(int(total * crackle)):
        add(rs.rand() * total, (rs.rand(60) * 2 - 1) * np.exp(-np.arange(60) / 8.0), 0.03 * rs.rand())
    m *= np.minimum(1.0, np.maximum(0.0, (total - np.arange(n_tot) / SR) / 1.5))
    m *= np.minimum(1.0, np.arange(n_tot) / SR / 0.8)
    return m / max(1e-6, np.abs(m).max()) * 0.35


def audio(brief, path):
    a = np.zeros(int(SR * TOTAL))
    def tone(t0, f, dur, vol, decay):
        n = int(SR * dur); t = np.arange(n) / SR
        w = np.sin(2 * np.pi * f * t) * np.exp(-decay * t) * np.minimum(1, t / 0.004) * vol
        i = int(SR * t0); a[i:i + n] += w[:len(a) - i]
    for k in range(int(REVEAL - THINK)):                       # quiet clock ticks
        tone(THINK + k, 1900 if k % 2 == 0 else 1500, 0.05, 0.11, 90)
    for j, f in enumerate((659, 880, 1319)):                   # soft reveal chime
        tone(FLASH + j * 0.07, f, 0.9, 0.12, 4.5)
    tone(TWIST, 523, 0.5, 0.09, 7)
    mix = music(brief, TOTAL) + a * 0.7
    mix = mix / max(1.0, np.abs(mix).max() / 0.92)
    with wave.open(path, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes((np.clip(mix, -1, 1) * 32767).astype(np.int16).tobytes())


def main():
    args = [x for x in sys.argv[1:] if not x.startswith("--")]
    brief = json.load(open(args[0]))
    if "--pick" in sys.argv:
        print("picked Q%d" % pick(brief)["number"]); return
    out = os.path.abspath(args[1]); os.makedirs(out, exist_ok=True)
    clip = Clip(brief)
    if "--preview" in sys.argv:
        for t in (0.5, 5.2, 9.6, 12.5, 16.0):
            clip.frame(t).save("%s/preview_%04.1f.png" % (out, t))
        print("preview frames for Q%d written to %s" % (clip.q["number"], out)); return
    wav, final = out + "/audio.wav", "%s/MIRROR_%s.mp4" % (out, brief["date"])
    audio(brief, wav)
    tmp = final + ".tmp.mp4"
    p = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
        "-s", "%dx%d" % (W, H), "-r", str(FPS), "-i", "-", "-i", wav, "-map", "0:v", "-map", "1:a",
        "-c:v", "libx264", "-crf", "18", "-preset", "veryfast", "-pix_fmt", "yuv420p",
        "-af", "highpass=f=120,lowpass=f=4500,loudnorm=I=-22:TP=-2:LRA=9", "-ar", "44100",
        "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", "-shortest", tmp], stdin=subprocess.PIPE)
    for k in range(int(round(TOTAL * FPS))):
        p.stdin.write(clip.frame(k / FPS).tobytes())
    p.stdin.close()
    if p.wait() != 0: raise SystemExit("ffmpeg failed")
    os.replace(tmp, final)
    print("picked Q%d (%d votes) -> %s" % (clip.q["number"], clip.q["totalVotes"], final))


if __name__ == "__main__":
    main()
