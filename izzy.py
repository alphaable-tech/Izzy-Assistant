#!/usr/bin/env python3
"""Izzy: a CLI assistant using only the Python standard library."""
import ast, getpass, hashlib, hmac, json, math, operator, os, re, secrets
import shutil, string, subprocess, threading, time, webbrowser
from pathlib import Path
from urllib.parse import quote_plus

MEMORY_FILE = Path(__file__).with_name("izzy_memory.json")

OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
       ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv,
       ast.Mod: operator.mod, ast.Pow: operator.pow,
       ast.USub: operator.neg, ast.UAdd: operator.pos}
FUNCS = {n: getattr(math, n) for n in
         ("sqrt", "sin", "cos", "tan", "log", "log10", "exp", "floor", "ceil")}
FUNCS.update(abs=abs, round=round, pow=None)
UNITS = {("km", "mi"): lambda v: v / 1.609344, ("mi", "km"): lambda v: v * 1.609344,
         ("kg", "lb"): lambda v: v / 0.45359237, ("lb", "kg"): lambda v: v * 0.45359237,
         ("c", "f"): lambda v: v * 9 / 5 + 32, ("f", "c"): lambda v: (v - 32) * 5 / 9}
PHRASES = {
    "french": {"hello": "bonjour", "thank you": "merci", "water": "eau"},
    "spanish": {"hello": "hola", "thank you": "gracias", "water": "agua"},
    "swahili": {"hello": "habari", "thank you": "asante", "water": "maji"},
    "japanese": {"hello": "konnichiwa", "thank you": "arigatou gozaimasu", "water": "mizu"},
    "korean": {"hello": "annyeonghaseyo", "thank you": "gamsahamnida", "water": "mul"},
}

def android(*cmd, text=None, timeout=60):
    """Run a Termux:API command. Return its output, or None if it can't run."""
    if not shutil.which(cmd[0]):
        return None
    try:
        r = subprocess.run(cmd, input=text, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout if r.returncode == 0 else None

def speak(text):
    return android("termux-tts-speak", text=text.replace("*", " times "), timeout=90) is not None

def from_speech(text):
    """Turn spoken wording into command syntax."""
    text = text.strip().rstrip(".?!")
    if re.search(r"\bwhat(?:'s| is)?(?: the)? (time|date)\b|\btime is it\b", text, re.I):
        return "time"
    text = re.sub(r"\b(calculate|what is)\b", "calc", text, flags=re.I)
    if re.search(r"\bcalc\b", text, re.I):
        for word, sign in (("plus", "+"), ("minus", "-"), ("times", "*"),
                           ("multiplied by", "*"), ("divided by", "/"), ("x", "*")):
            text = re.sub(rf"(?<=\s){word}(?=\s)", sign, text, flags=re.I)
    if re.search(r"\bconvert\b", text, re.I):
        text = re.sub(r"\s+to\b", "", text, flags=re.I)
        for word, unit in (("kilometers?|kilometres?", "km"), ("miles?", "mi"),
                           ("kilograms?|kilos?", "kg"), ("pounds?", "lb"),
                           ("celsius", "c"), ("fahrenheit", "f")):
            text = re.sub(rf"\b({word})\b", unit, text, flags=re.I)
    return text

def safe_math(expr):
    def ev(n):
        if isinstance(n, ast.Constant) and type(n.value) in (int, float):
            return n.value
        if isinstance(n, ast.Name) and n.id in ("pi", "e"):
            return getattr(math, n.id)
        if isinstance(n, ast.UnaryOp) and type(n.op) in OPS:
            return OPS[type(n.op)](ev(n.operand))
        if isinstance(n, ast.BinOp) and type(n.op) in OPS:
            a, b = ev(n.left), ev(n.right)
            return power(a, b) if isinstance(n.op, ast.Pow) else OPS[type(n.op)](a, b)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in FUNCS:
            args = [ev(a) for a in n.args]
            return power(*args) if n.func.id == "pow" else FUNCS[n.func.id](*args)
        raise ValueError("unsupported expression")

    def power(a, b):
        # float math overflows cleanly instead of hanging on huge integers
        r = float(a) ** float(b)
        if isinstance(r, complex):
            raise ValueError("result is not a real number")
        return r

    return ev(ast.parse(expr.replace("^", "**"), mode="eval").body)

def hash_pw(pw, salt):
    return hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), 200_000).hex()

def new_password():
    while True:
        pw = getpass.getpass("New admin password (6+ characters): ")
        if len(pw) >= 6 and pw == getpass.getpass("Repeat it: "):
            return pw
        print("Too short or didn't match.")

class Izzy:
    def __init__(self, path=MEMORY_FILE):
        self.path = path
        self.last, self.hands_free = "", False
        self.sound, self.warned = True, False
        self.data = dict(name="Izzy", salt="", admin_hash="", history=[], notes=[],
                         todos=[], phrases={k: dict(v) for k, v in PHRASES.items()},
                         custom_skills={})
        if path.exists():
            try:
                self.data.update(json.loads(path.read_text(encoding="utf-8")))
            except (ValueError, OSError) as e:
                raise SystemExit(f"Can't read {path} ({e}). Fix or move it first.")
        if not self.data["admin_hash"]:
            self.set_password(new_password())
        # name: (function, usage, needs confirmation)
        self.skills = {
            "calc": (self.calc, "calc sqrt(144)+5", False),
            "convert": (self.convert, "convert 10 km mi", False),
            "trend": (self.trend, "trend 100,102,105,108", False),
            "translate": (self.translate, "translate french thank you", False),
            "teach": (self.teach, "teach french | cat | chat", True),
            "note": (self.note, "note buy milk", True),
            "notes": (self.notes, "notes [search word]", False),
            "delnote": (self.delnote, "delnote 1", True),
            "todo": (self.todo, "todo [add <task> | done <number>]", False),
            "timer": (self.timer, "timer 60 check the rice", True),
            "time": (lambda _: time.strftime("%A %d %B %Y, %H:%M"), "time", False),
            "password": (self.password, "password 16", False),
            "search": (self.search, "search python tutorials", True),
            "history": (self.history, "history", False),
            "help": (self.help, "help", False),
            "voice": (self.voice, "voice (then speak a command)", False),
            "listen": (self.listen, "listen (hands-free; say 'Izzy stop listening')", False),
            "check": (self.check, "check (test phone features)", False),
            "mute": (lambda _: self.set_sound(False), "mute", False),
            "unmute": (lambda _: self.set_sound(True), "unmute", False),
        }

    def save(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)  # a crash can't leave a half-written file

    def set_password(self, pw):
        self.data["salt"] = secrets.token_hex(16)
        self.data["admin_hash"] = hash_pw(pw, self.data["salt"])
        self.save()

    def confirm(self, question):
        if self.hands_free:
            question += " Say yes or no."
            print(question)
            speak(question)
            return (self.hear() or "").lower().strip(" .!") in ("yes", "yeah", "yes please")
        return input(f"{question} [yes/no]: ").strip().lower() in ("y", "yes")

    def calc(self, a):
        return f"Result: {safe_math(a):.12g}"

    def convert(self, a):
        value, src, dst = a.lower().split()
        return f"{value} {src} = {UNITS[src, dst](float(value)):.4g} {dst}"

    def trend(self, a):
        p = [float(x) for x in a.split(",") if x.strip()]
        if len(p) < 4 or p[0] == 0:
            return "Give at least 4 prices, not starting at 0."
        short, long = sum(p[-3:]) / 3, sum(p) / len(p)
        way = "upward" if short > long else "downward" if short < long else "flat"
        return (f"Last-3 average {short:.2f}, overall {long:.2f}, change "
                f"{(p[-1] - p[0]) / p[0]:+.2%}: {way} (not financial advice).")

    def translate(self, a):
        lang, phrase = a.lower().split(" ", 1)
        return self.data["phrases"].get(lang, {}).get(phrase, "I don't know that yet. Use teach.")

    def teach(self, a):
        lang, src, dst = (x.strip() for x in a.split("|"))
        if not (lang and src and dst):
            raise ValueError
        self.data["phrases"].setdefault(lang.lower(), {})[src.lower()] = dst
        return "Learned."

    def note(self, a):
        if not a:
            raise ValueError
        self.data["notes"].append(a)
        return f"Saved note #{len(self.data['notes'])}."

    def notes(self, a):
        found = [f"{i}. {n}" for i, n in enumerate(self.data["notes"], 1) if a.lower() in n.lower()]
        return "\n".join(found) or "No matching notes."

    def pick(self, items, number):
        i = int(number) - 1
        if not 0 <= i < len(items):
            raise ValueError
        return i

    def delnote(self, a):
        return f"Deleted: {self.data['notes'].pop(self.pick(self.data['notes'], a))}"

    def todo(self, a):
        todos = self.data["todos"]
        verb, _, rest = a.partition(" ")
        if verb == "add" and rest:
            todos.append(rest)
            return f"Added task #{len(todos)}."
        if verb == "done":
            return f"Completed: {todos.pop(self.pick(todos, rest))}"
        if verb:
            raise ValueError
        return "\n".join(f"{i}. {t}" for i, t in enumerate(todos, 1)) or "No open tasks."

    def timer(self, a):
        secs, _, label = a.partition(" ")
        secs = int(secs)
        if not 0 < secs <= 86400:
            raise ValueError
        def ring():
            message = f"Timer done: {label or 'time is up'}"
            print(f"\n\a{message}")
            android("termux-vibrate", "-d", "1000")
            speak(message)

        t = threading.Timer(secs, ring)
        t.daemon = True
        t.start()
        return f"Timer set for {secs}s (only while Izzy stays open)."

    def password(self, a):
        n = int(a or 16)
        if not 8 <= n <= 128:
            raise ValueError
        chars = string.ascii_letters + string.digits + "!@#$%^&*-_"
        return "".join(secrets.choice(chars) for _ in range(n))

    def search(self, a):
        if not a:
            raise ValueError
        url = "https://duckduckgo.com/?q=" + quote_plus(a)
        opened = android("termux-open-url", url) is not None or webbrowser.open(url)
        return "Opened in your browser." if opened else f"Open this: {url}"

    def history(self, _):
        return "\n".join(self.data["history"][-10:]) or "No history yet."

    def help(self, _):
        lines = [usage for _, usage, _ in self.skills.values()]
        lines += ["admin rename <name> | addskill <cmd>|<reply> | passwd | clear", "exit"]
        custom = ", ".join(self.data["custom_skills"]) or "none"
        return "\n".join(lines) + f"\nCustom skills: {custom}"

    def set_sound(self, on):
        self.sound = on
        return "Sound on." if on else "Sound off."

    def voice(self, _):
        out = android("termux-dialog", "speech")
        try:
            heard = json.loads(out or "").get("text", "").strip()
        except ValueError:
            heard = ""
        if not heard:
            return "I couldn't hear you. Check Termux:API and microphone permission."
        print(f"Heard: {heard}")
        command = from_speech(heard)
        if re.search(r"\bvoice$", command, re.I):
            return "Say a command."
        return self.respond(command)[1]

    def hear(self):
        """One round of speech recognition. None means it failed."""
        out = android("termux-speech-to-text", timeout=30)
        if out is None:
            return None
        lines = [line.strip() for line in out.splitlines() if line.strip()]
        return lines[-1] if lines else ""

    def listen(self, _):
        if self.hands_free:
            return "I'm already listening."
        self.hands_free, awake, failures = True, False, 0
        android("termux-wake-lock")
        print(f"Listening. Say '{self.data['name']}' then a command. Ctrl+C stops.")
        try:
            while failures < 3:
                heard = self.hear()
                if heard is None:
                    failures += 1
                    time.sleep(2)
                    continue
                failures = 0
                names = [self.data["name"]]
                if names[0].lower() == "izzy":
                    names += ["izzie", "lizzy"]  # common mishearings
                wake = "|".join(map(re.escape, names))
                m = re.match(rf"(?:(?:hey|hi|hello|ok|okay)\s+)?(?:{wake})(?!\w)[\s,.:!?]*", heard, re.I)
                if not m and not awake:
                    continue  # not talking to Izzy
                command = from_speech(heard[m.end():] if m else heard)
                awake = not command
                if command.lower() in ("stop", "stop listening", "exit", "quit"):
                    speak("I've stopped listening.")
                    return "Stopped listening."
                if not command:
                    reply, cmd = "Yes?", ""
                elif command.split()[0].lower() in ("admin", "voice", "listen"):
                    reply, cmd = "Please type that one.", ""
                else:
                    print(f"Heard: {command}")
                    reply, cmd = self.respond(command)[1], self.last
                print(f"{self.data['name']}: {reply}")
                self.say(cmd, reply)
            return "Speech recognition isn't working. Check Termux:API and microphone permission."
        except KeyboardInterrupt:
            return "Stopped listening."
        finally:
            self.hands_free, self.last = False, "listen"
            android("termux-wake-unlock")

    def check(self, _):
        missing = [c for c in ("termux-tts-speak", "termux-speech-to-text", "termux-dialog",
                               "termux-vibrate", "termux-open-url", "termux-wake-lock")
                   if not shutil.which(c)]
        if missing:
            return f"Missing: {', '.join(missing)}. Run: pkg install termux-api termux-tools"
        results = []
        spoke = speak("This is a speech test.")
        results.append("Speech: " + ("sent (did you hear it?)" if spoke else "FAILED"))
        buzzed = android("termux-vibrate", "-d", "500", timeout=15) is not None
        results.append("Vibration: " + ("sent" if buzzed else "FAILED"))
        print("Say something now...")
        heard = self.hear()
        results.append(f"Microphone: heard '{heard}'" if heard else
                       "Microphone: FAILED (allow it for Termux:API in Android settings)")
        return "\n".join(results)

    def say(self, cmd, reply):
        if not self.sound:
            return
        if "password" in cmd.split():
            reply = "Your password is on the screen."
        elif cmd.endswith("help"):
            reply = "The command list is on the screen."
        if not speak(reply) and not self.warned:
            self.warned = True
            print("(No speech: install the Termux:API app and run: pkg install termux-api)")

    def admin(self, a):
        attempt = getpass.getpass("Admin password: ")
        if not hmac.compare_digest(hash_pw(attempt, self.data["salt"]), self.data["admin_hash"]):
            return "Access denied."
        sub, _, rest = a.partition(" ")
        if sub == "rename" and rest.strip():
            self.data["name"] = rest.strip()[:24]
            result = f"I'm now {self.data['name']}."
        elif sub == "addskill" and "|" in rest:
            cmd, reply = (x.strip() for x in rest.split("|", 1))
            cmd = cmd.lower()
            if not cmd or " " in cmd or cmd in self.skills or cmd in ("admin", "exit", "quit"):
                return "Pick a new one-word command."
            self.data["custom_skills"][cmd] = reply
            result = f"Added '{cmd}'."
        elif sub == "passwd":
            self.set_password(new_password())
            return "Password changed."
        elif sub == "clear" and self.confirm("Clear notes, tasks and history?"):
            for key in ("notes", "todos", "history"):
                self.data[key].clear()
            result = "Cleared."
        else:
            return "Nothing changed."
        self.save()
        return result

    def respond(self, text):
        """Return (keep_running, reply)."""
        text = text.strip()
        name = self.data["name"]
        m = re.match(rf"(?:(?:hey|hi|hello)\s+)?{re.escape(name)}(?!\w)[\s,:;!?]*", text, re.I)
        if m:
            text = text[m.end():]
        if not text:
            return True, f"Yes? Type help to see what I can do." if m else ""
        cmd, *rest = text.split(maxsplit=1)
        cmd, arg = cmd.lower(), rest[0] if rest else ""
        if cmd != "voice":
            self.last = cmd
        if cmd in ("exit", "quit"):
            return False, "Goodbye."
        if cmd == "admin":
            return True, self.admin(arg)
        if cmd in self.data["custom_skills"]:
            return True, self.data["custom_skills"][cmd]
        if cmd not in self.skills:
            return True, f"I don't know '{cmd}'. Type help."
        func, usage, ask = self.skills[cmd]
        changes = ask or (cmd == "todo" and arg)
        if changes and not self.confirm(f"Run '{cmd} {arg}'?"):
            return True, "Cancelled."
        try:
            reply = func(arg)
        except (ValueError, KeyError, TypeError, SyntaxError, ArithmeticError, RecursionError):
            return True, f"Couldn't do that. Example: {usage}"
        if changes:  # only actions are logged; never passwords or history itself
            self.data["history"] = (self.data["history"] + [f"{time.strftime('%F %T')} {cmd} {arg}"])[-200:]
            self.save()
        return True, reply

    def run(self):
        print(f"(( ● )) {self.data['name']} is ACTIVE. Type help or exit.")
        try:
            running = True
            while running:
                running, reply = self.respond(input("You > "))
                if reply:
                    print(f"{self.data['name']}: {reply}")
                    self.say(self.last, reply)
        except (KeyboardInterrupt, EOFError):
            print()
        print(f"( ○ ) {self.data['name']} is IDLE.")

if __name__ == "__main__":
    Izzy().run()
