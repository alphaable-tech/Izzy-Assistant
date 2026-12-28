import ast
import base64
import certifi
import ssl
import json
import math
import operator
import os
import threading
import urllib.request
from pathlib import Path

from kivy.app import App
from kivy.clock import Clock
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.gridlayout import GridLayout
from kivy.uix.label import Label
from kivy.uix.textinput import TextInput
from kivy.uix.button import Button
from kivy.uix.scrollview import ScrollView
from kivy.uix.popup import Popup
from kivy.uix.widget import Widget
from kivy.graphics import Color, RoundedRectangle, Ellipse, Line

# Android APIs are available in the Android APK through python-for-android/Pyjnius.
try:
    from android.permissions import Permission, request_permissions
    from android.activity import bind as android_bind
    from android import mActivity
    from jnius import autoclass, PythonJavaClass, java_method
    ANDROID = True
except Exception:
    ANDROID = False

if ANDROID:
    class _TTSListener(PythonJavaClass):
        __javainterfaces__ = ['android/speech/tts/TextToSpeech$OnInitListener']
        __javacontext__ = 'app'

        def __init__(self, app):
            super().__init__()
            self.app = app


        @java_method('(I)V')
        def onInit(self, status):
            Clock.schedule_once(lambda dt: self.app._tts_ready(status), 0)


BG = (0.025, 0.03, 0.065, 1)
PANEL = (0.075, 0.085, 0.14, 1)
ACCENT = (0.47, 0.29, 0.96, 1)
TEXT = (0.94, 0.95, 1, 1)
MUTED = (0.63, 0.68, 0.78, 1)
DEFAULT_WORKER = 'https://broad-mode-2bc6izzy-ai-backend.andalaable.workers.dev'

OPS = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod, ast.USub: operator.neg, ast.UAdd: operator.pos}
FUNCS = {name: getattr(math, name) for name in
         ('sqrt', 'sin', 'cos', 'tan', 'log', 'log10', 'exp', 'floor', 'ceil')}
FUNCS.update(abs=abs, round=round)


def safe_math(expression):
    def ev(node):
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return node.value
        if isinstance(node, ast.Name) and node.id in ('pi', 'e'):
            return getattr(math, node.id)
        if isinstance(node, ast.UnaryOp) and type(node.op) in OPS:
            return OPS[type(node.op)](ev(node.operand))
        if isinstance(node, ast.BinOp) and type(node.op) in OPS:
            return OPS[type(node.op)](ev(node.left), ev(node.right))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in FUNCS:
            return FUNCS[node.func.id](*(ev(arg) for arg in node.args))
        raise ValueError('Unsupported calculation')

    result = ev(ast.parse(expression.replace('^', '**'), mode='eval').body)
    if isinstance(result, (int, float)) and not math.isfinite(result):
        raise ValueError('Result is not finite')
    return result


class IzzyOrb(Widget):
    """Lightweight animated pseudo-3D sphere with colour bloom, glints and ripple rings."""
    def __init__(self, **kwargs):
        self.phase = 0.0
        self.mode = 'idle'
        super().__init__(**kwargs)
        self.bind(pos=self.redraw, size=self.redraw)
        Clock.schedule_interval(self._tick, 1.0 / 30.0)

    def set_mode(self, mode):
        self.mode = mode
        self.redraw()

    def _tick(self, dt):
        self.phase += dt * (2.0 if self.mode == 'speaking' else 0.8)
        self.redraw()
        return True

    def redraw(self, *_):
        self.canvas.clear()
        side = min(self.width, self.height)
        if side < 8:
            return
        cx, cy = self.center_x, self.center_y
        r = side * (0.31 if self.mode == 'idle' else 0.34)
        r *= 1.0 + (0.035 if self.mode == 'speaking' else 0.012) * math.sin(self.phase * 2.8)
        glow = 0.12 if self.mode == 'idle' else 0.22
        with self.canvas:
            Color(0.25, 0.12, 0.95, glow * 0.45)
            Ellipse(pos=(cx-r*1.55, cy-r*1.55), size=(r*3.1, r*3.1))
            Color(0.04, 0.70, 0.95, glow * 0.36)
            Ellipse(pos=(cx-r*1.32, cy-r*1.32), size=(r*2.64, r*2.64))

            Color(0.045, 0.04, 0.17, 0.98)
            Ellipse(pos=(cx-r, cy-r), size=(2*r, 2*r))
            Color(0.30 + 0.10*math.sin(self.phase), 0.10, 0.90, 0.67)
            Ellipse(pos=(cx-r*0.86, cy-r*0.42), size=(r*1.55, r*1.35))
            Color(0.02, 0.68 + 0.1*math.sin(self.phase*1.3), 0.98, 0.45)
            Ellipse(pos=(cx-r*0.18, cy-r*0.82), size=(r*1.02, r*1.62))
            Color(0.98, 0.20, 0.56, 0.37)
            Ellipse(pos=(cx-r*0.76, cy-r*0.02), size=(r*0.94, r*1.02))
            Color(0.10, 0.07, 0.28, 0.30)
            Ellipse(pos=(cx-r*0.80, cy-r*0.92), size=(r*1.62, r*0.88))

            # Specular reflection and soft luminous highlight.
            Color(0.90, 0.96, 1.0, 0.64)
            Ellipse(pos=(cx-r*0.48, cy+r*0.38), size=(r*0.52, r*0.24))
            Color(0.48, 0.92, 1.0, 0.32)
            Ellipse(pos=(cx-r*0.38, cy+r*0.27), size=(r*0.74, r*0.16))

            # Stylised ripple/foam rings and moving illumination shafts.
            for k in range(3):
                q = (self.phase * (1.7 if self.mode == 'speaking' else 0.8) + k*2.1) % 6.28
                scale = 1.07 + 0.12*(q/6.28)
                alpha = (0.30 if self.mode == 'speaking' else 0.13) * (1.0-q/6.28)
                Color(0.25, 0.78, 1.0, alpha)
                Line(ellipse=(cx-r*scale, cy-r*scale, 2*r*scale, 2*r*scale), width=1.0)
            for k in range(7):
                a = self.phase*0.22 + k*(math.pi*2/7)
                x1, y1 = cx+math.cos(a)*r*1.12, cy+math.sin(a)*r*1.12
                x2, y2 = cx+math.cos(a)*r*1.42, cy+math.sin(a)*r*1.42
                Color(0.42, 0.72, 1.0, 0.13 if self.mode == 'idle' else 0.28)
                Line(points=[x1, y1, x2, y2], width=1.0)
            for k in range(12):
                a = self.phase*0.31 + k*2.399
                rr = r*(1.22 + 0.13*math.sin(self.phase+k))
                x, y = cx+math.cos(a)*rr, cy+math.sin(a)*rr
                Color(0.35, 0.84, 1.0, 0.36)
                Ellipse(pos=(x-1.2, y-1.2), size=(2.4, 2.4))


class IzzyApp(App):
    def on_start(self):
        if ANDROID:
            try:
                android_bind(on_activity_result=self.on_activity_result)
                TTS = autoclass('android.speech.tts.TextToSpeech')
                self._tts_class = TTS
                self._tts_listener = _TTSListener(self)
                self.tts = TTS(mActivity, self._tts_listener)
            except Exception as exc:
                self.tts_error = str(exc)

    def _tts_ready(self, status):
        try:
            if status == self._tts_class.SUCCESS:
                Locale = autoclass('java.util.Locale')
                self.tts.setLanguage(Locale.getDefault())
                self.tts_is_ready = True
                if hasattr(self, 'voice_status'):
                    self.voice_status.text = 'Spoken replies are ready.'
            else:
                self.tts_is_ready = False
                self.tts_error = 'Android text-to-speech did not initialise.'
        except Exception as exc:
            self.tts_is_ready = False
            self.tts_error = str(exc)

    def speak_reply(self, message):
        if not self.voice_replies:
            return
        if not ANDROID or not getattr(self, 'tts_is_ready', False):
            self.tts_error = 'Android text-to-speech is not ready. Check your phone TTS engine.'
            return
        try:
            self.tts.speak(str(message), self._tts_class.QUEUE_FLUSH, None, 'izzy_reply')
            if self.orb:
                self.orb.set_mode('speaking')
                Clock.schedule_once(lambda dt: self.orb.set_mode('idle'), 4)
        except Exception as exc:
            self.tts_error = str(exc)

    def build(self):
        self.title = 'Izzy'
        self.path = Path(self.user_data_dir) / 'izzy_memory.json'
        self.data = {
            'memories': [], 'notes': [], 'todos': [],
            'settings': {
                'worker_url': DEFAULT_WORKER, 'access_token': '',
                'online_enabled': True, 'voice_replies': True,
                'confirm_sensitive': True
            }
        }
        try:
            if self.path.exists():
                saved = json.loads(self.path.read_text(encoding='utf-8'))
                if isinstance(saved, dict):
                    self.data.update(saved)
        except Exception:
            pass
        for key in ('memories', 'notes', 'todos'):
            self.data.setdefault(key, [])
        self.data.setdefault('settings', {})
        defaults = {
            'worker_url': DEFAULT_WORKER, 'access_token': '',
            'online_enabled': True, 'voice_replies': True,
            'confirm_sensitive': True
        }
        for key, value in defaults.items():
            self.data['settings'].setdefault(key, value)

        self.chat_history = []
        self.chat_busy = False
        self.voice_replies = bool(self.data['settings'].get('voice_replies', True))
        self.tts = None
        self.tts_is_ready = False
        self.tts_error = ''
        self.orb = None
        self.flashlight_on = False

        self.root_box = BoxLayout(orientation='vertical', padding=dp(8), spacing=dp(6))
        with self.root_box.canvas.before:
            Color(*BG)
            self.bg_rect = RoundedRectangle(pos=self.root_box.pos, size=self.root_box.size, radius=[0])
        self.root_box.bind(pos=self.update_bg, size=self.update_bg)

        header = BoxLayout(size_hint_y=None, height=dp(42), spacing=dp(4))
        header.add_widget(Label(text='IZZY', color=TEXT, bold=True, font_size='21sp'))
        self.status = Label(text='â— READY', color=(0.45, 0.88, 0.72, 1), font_size='10sp')
        header.add_widget(self.status)
        self.root_box.add_widget(header)

        self.page_area = BoxLayout()
        self.root_box.add_widget(self.page_area)
        self.pages = ('Home', 'Chat', 'Memory', 'Tools', 'Voice', 'Settings')
        self.nav = GridLayout(cols=len(self.pages), size_hint_y=None, height=dp(50), spacing=dp(2))
        for page in self.pages:
            button = Button(text=page, font_size='10sp', color=TEXT,
                            background_normal='', background_color=PANEL)
            button.bind(on_release=lambda _, p=page.lower(): self.show_page(p))
            self.nav.add_widget(button)
        self.root_box.add_widget(self.nav)
        self.show_page('home')
        return self.root_box

    def update_bg(self, *_):
        self.bg_rect.pos = self.root_box.pos
        self.bg_rect.size = self.root_box.size

    def panel(self, orientation='vertical', **kwargs):
        box = BoxLayout(orientation=orientation, padding=dp(9), spacing=dp(7), **kwargs)
        with box.canvas.before:
            Color(*PANEL)
            rect = RoundedRectangle(pos=box.pos, size=box.size, radius=[dp(14)])
        box.bind(pos=lambda w, v: setattr(rect, 'pos', v),
                 size=lambda w, v: setattr(rect, 'size', v))
        return box

    def heading(self, title, subtitle=''):
        box = BoxLayout(orientation='vertical', size_hint_y=None, height=dp(54), spacing=dp(1))
        box.add_widget(Label(text=title, color=TEXT, bold=True, font_size='19sp'))
        if subtitle:
            box.add_widget(Label(text=subtitle, color=MUTED, font_size='10sp'))
        return box

    def button(self, title, callback, accent=False, height=44):
        b = Button(text=title, size_hint_y=None, height=dp(height),
                   background_normal='', background_color=ACCENT if accent else PANEL,
                   color=TEXT, font_size='12sp')
        b.bind(on_release=lambda *_: callback())
        return b

    def show_page(self, page):
        self.page_area.clear_widgets()
        self.current_page = page
        for b in self.nav.children:
            b.background_color = ACCENT if b.text.lower() == page else PANEL
        if page != 'voice':
            self.orb = None

        if page == 'home':
            root = BoxLayout(orientation='vertical', spacing=dp(8))
            hero = self.panel(size_hint_y=None, height=dp(245))
            self.orb = IzzyOrb(size_hint_y=None, height=dp(135))
            hero.add_widget(self.orb)
            hero.add_widget(Label(text='Hello, Iâ€™m Izzy', color=TEXT, bold=True, font_size='22sp'))
            hero.add_widget(Label(text='Your personal AI assistant', color=MUTED, font_size='12sp'))
            hero.add_widget(Label(text='Online AI + local Qwen fallback', color=(0.55,0.86,0.72,1), font_size='10sp'))
            root.add_widget(hero)
            root.add_widget(self.heading('Your workspace', 'Choose where to begin'))
            grid = GridLayout(cols=2, spacing=dp(7))
            for title, desc, target in (
                ('Chat', 'Talk or type to Izzy', 'chat'),
                ('Memory', f'{len(self.data["memories"])} saved facts', 'memory'),
                ('Tools', 'Notes, tasks and phone settings', 'tools'),
                ('Voice', 'Speak and hear replies', 'voice'),
                ('Settings', 'Online connection and permissions', 'settings')
            ):
                tile = self.panel()
                tile.add_widget(Label(text=title, color=TEXT, bold=True))
                tile.add_widget(Label(text=desc, color=MUTED, font_size='10sp'))
                tile.add_widget(self.button('Open', lambda p=target: self.show_page(p), True))
                grid.add_widget(tile)
            root.add_widget(grid)
            self.page_area.add_widget(root)

        elif page == 'chat':
            root = self.panel()
            root.add_widget(self.heading('Chat with Izzy', 'Online AI with local Qwen fallback'))
            self.orb = IzzyOrb(size_hint_y=None, height=dp(138))
            root.add_widget(self.orb)
            self.chat_scroll = ScrollView()
            self.chat_label = Label(text='[b]Izzy[/b]: Hello! Type, speak, or show me a picture.\n\n',
                markup=True, color=TEXT, font_size='13sp', size_hint_y=None,
                halign='left', valign='top')
            self.chat_label.bind(width=lambda w, v: setattr(w, 'text_size', (v, None)),
                texture_size=lambda w, v: setattr(w, 'height', v[1]+dp(18)))
            self.chat_scroll.add_widget(self.chat_label)
            root.add_widget(self.chat_scroll)
            row = BoxLayout(size_hint_y=None, height=dp(46), spacing=dp(3))
            self.chat_input = TextInput(hint_text='Message Izzy...', multiline=False,
                foreground_color=TEXT, background_color=(0.12,0.14,0.21,1), font_size='13sp')
            row.add_widget(self.chat_input)
            mic = Button(text='ðŸŽ™', size_hint_x=.16, background_normal='', background_color=PANEL)
            mic.bind(on_release=lambda *_: self.start_voice_input())
            row.add_widget(mic)
            camera = Button(text='ðŸ“·', size_hint_x=.16, background_normal='', background_color=PANEL)
            camera.bind(on_release=lambda *_: self.start_camera_input())
            row.add_widget(camera)
            send = Button(text='Send', size_hint_x=.20, background_normal='', background_color=ACCENT)
            send.bind(on_release=lambda *_: self.send_chat())
            self.chat_input.bind(on_text_validate=lambda *_: self.send_chat())
            row.add_widget(send)
            root.add_widget(row)
            self.page_area.add_widget(root)

        elif page == 'memory':
            root = self.panel()
            root.add_widget(self.heading('Izzyâ€™s memory', 'Saved privately on this phone'))
            root.add_widget(self.button('+ Add memory', self.add_memory_prompt, True))
            listing = BoxLayout(orientation='vertical', size_hint_y=None, spacing=dp(5))
            listing.bind(minimum_height=listing.setter('height'))
            for index, fact in enumerate(self.data['memories'], 1):
                listing.add_widget(Label(text=f'{index}. {fact}', color=TEXT,
                    size_hint_y=None, height=dp(40), halign='left'))
            scroll = ScrollView()
            scroll.add_widget(listing)
            root.add_widget(scroll)
            self.page_area.add_widget(root)

        elif page == 'tools':
            root = self.panel()
            root.add_widget(self.heading('Tools & device settings', 'Only actions supported by Android are shown'))
            for title, action in (
                ('Calculator', self.calculator),
                ('Add a note', self.add_note_prompt),
                ('Add a task', self.add_task_prompt),
                ('Show saved notes and tasks', self.show_notes_tasks),
                ('Volume up', lambda: self.adjust_volume(1)),
                ('Volume down', lambda: self.adjust_volume(-1)),
                ('Open Wi-Fi settings', self.open_wifi_settings),
                ('Open Android permissions', self.open_android_app_settings)
            ):
                root.add_widget(self.button(title, action))
            self.page_area.add_widget(root)

        elif page == 'voice':
            root = self.panel()
            root.add_widget(self.heading('Voice with Izzy', 'Tap to speak; spoken answers are enabled below.'))
            self.orb = IzzyOrb(size_hint_y=None, height=dp(220))
            root.add_widget(self.orb)
            self.voice_status = Label(text='Tap Speak and talk in the Android speech window.',
                color=TEXT, halign='center', valign='middle', size_hint_y=None, height=dp(54))
            root.add_widget(self.voice_status)
            root.add_widget(self.button('Speak to Izzy', self.start_voice_input, True))
            root.add_widget(self.button('Look through camera', self.start_camera_input))
            state = 'Voice replies: ON' if self.voice_replies else 'Voice replies: OFF'
            root.add_widget(self.button(state, self.toggle_voice_replies))
            root.add_widget(Label(text='Hands-free wake-word listening is not enabled in this build.',
                color=MUTED, font_size='10sp'))
            self.page_area.add_widget(root)
            if self.tts_is_ready:
                self.voice_status.text = 'Android speech and spoken replies are ready.'
            elif self.tts_error:
                self.voice_status.text = 'TTS status: ' + self.tts_error

        elif page == 'settings':
            root = self.panel()
            root.add_widget(self.heading('Settings & Permission Centre', 'Connect online AI and review Android permissions.'))
            cfg = self.data['settings']
            root.add_widget(Label(text='Cloudflare Worker URL', color=MUTED, size_hint_y=None, height=dp(20)))
            self.worker_url_input = TextInput(text=cfg.get('worker_url',''), multiline=False,
                size_hint_y=None, height=dp(42), foreground_color=TEXT,
                background_color=(0.12,0.14,0.21,1))
            root.add_widget(self.worker_url_input)
            root.add_widget(Label(text='Izzy access token (Worker token, not the OpenAI key)',
                color=MUTED, size_hint_y=None, height=dp(28), font_size='10sp'))
            self.worker_token_input = TextInput(text=cfg.get('access_token',''), password=True,
                multiline=False, size_hint_y=None, height=dp(42), foreground_color=TEXT,
                background_color=(0.12,0.14,0.21,1))
            root.add_widget(self.worker_token_input)
            online_text = 'Online AI: ON' if cfg.get('online_enabled', True) else 'Online AI: OFF'
            root.add_widget(self.button(online_text, self.toggle_online_ai))
            root.add_widget(self.button('Save connection settings', self.save_connection_settings, True))
            root.add_widget(self.button('Test online connection', self.test_online_connection))
            voice_text = 'Voice replies: ON' if self.voice_replies else 'Voice replies: OFF'
            root.add_widget(self.button(voice_text, self.toggle_voice_replies))
            root.add_widget(self.button('Open Android app permissions', self.open_android_app_settings))
            root.add_widget(Label(text='Safe mode: low-risk actions can be automatic; sensitive actions must ask first. The app stores its Worker token in private app storage. Camera photos are sent only when you ask for image analysis.',
                color=MUTED, font_size='9sp', halign='center'))
            self.page_area.add_widget(root)

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix('.tmp')
        temp.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), encoding='utf-8')
        os.replace(temp, self.path)

    def popup(self, title, message):
        Popup(title=title, content=Label(text=str(message)),
              size_hint=(.88,.42)).open()

    def ask(self, title, hint, callback):
        content = BoxLayout(orientation='vertical', padding=dp(10), spacing=dp(8))
        field = TextInput(hint_text=hint, multiline=False, size_hint_y=None, height=dp(44))
        content.add_widget(field)
        buttons = BoxLayout(size_hint_y=None, height=dp(42))
        pop = Popup(title=title, content=content, size_hint=(.9,None), height=dp(160))
        ok = Button(text='Save')
        cancel = Button(text='Cancel')
        ok.bind(on_release=lambda *_: (pop.dismiss(), callback(field.text.strip())))
        cancel.bind(on_release=pop.dismiss)
        buttons.add_widget(ok)
        buttons.add_widget(cancel)
        content.add_widget(buttons)
        pop.open()

    def add_memory_prompt(self):
        self.ask('Add memory', 'What should Izzy remember?', self.add_memory)

    def add_memory(self, text):
        if text:
            self.data['memories'].append(text)
            self.save()
            self.popup('Memory saved', 'Izzy can use this fact in future conversations on this phone.')
            self.show_page('memory')

    def add_note_prompt(self):
        self.ask('New note', 'Write your note', self.add_note)

    def add_note(self, text):
        if text:
            self.data['notes'].append(text)
            self.save()
            self.popup('Note saved', text)

    def add_task_prompt(self):
        self.ask('New task', 'What do you need to do?', self.add_task)

    def add_task(self, text):
        if text:
            self.data['todos'].append({'task': text, 'done': False})
            self.save()
            self.popup('Task saved', text)

    def show_notes_tasks(self):
        notes = '\n'.join(f'Note {i+1}: {x}' for i,x in enumerate(self.data['notes'])) or 'No notes.'
        tasks = '\n'.join(f'Task {i+1}: {x["task"]}' for i,x in enumerate(self.data['todos'])) or 'No tasks.'
        self.popup('Notes and tasks', notes + '\n\n' + tasks)

    def calculator(self):
        self.ask('Calculator', 'Example: sqrt(81) + 5 * 2',
                 lambda value: self.popup('Result', safe_math(value) if value else 'Enter a calculation.'))

    def append_chat(self, who, message):
        if not hasattr(self, 'chat_label'):
            return
        safe = str(message).replace('[','(').replace(']',')')
        self.chat_label.text += f'[b]{who}[/b]: {safe}\n\n'
        Clock.schedule_once(lambda dt: setattr(self.chat_scroll, 'scroll_y', 0), .12)

    def send_chat(self, image_base64=None, message_override=None):
        message = (message_override if message_override is not None else self.chat_input.text).strip()
        if not message or self.chat_busy:
            return
        if hasattr(self, 'chat_input'):
            self.chat_input.text = ''
        self.append_chat('You', message)
        if message.lower().startswith('remember:'):
            fact = message[len('remember:'):].strip()
            if fact:
                self.data['memories'].append(fact)
                self.save()
                reply = 'I saved that in my memory on this phone.'
                self.append_chat('Izzy', reply)
                self.speak_reply(reply)
            else:
                self.append_chat('Izzy', 'Tell me what you want me to remember.')
            return

        self.chat_busy = True
        self.status.text = 'â— THINKINGâ€¦'
        if self.orb:
            self.orb.set_mode('thinking')
        self.chat_history.append({'role':'user','content':message})
        threading.Thread(target=self.chat_worker,
            args=(self.chat_history[-12:].copy(), image_base64), daemon=True).start()

    def chat_worker(self, history, image_base64=None):
        cfg = self.data.get('settings', {})
        online_error = None
        if cfg.get('online_enabled') and cfg.get('worker_url') and cfg.get('access_token'):
              try:
                url = cfg['worker_url'].rstrip('/') + '/chat'
                memory = '\n'.join('- '+str(x) for x in self.data.get('memories', [])[-30:])
                payload = {
                    'messages': history,
                    'system_prompt': 'You are Izzy, a friendly, capable and honest personal AI assistant. Use these saved memories when relevant:\n' + (memory or 'No saved memories.'),
                    'image_base64': image_base64
                }
                request = urllib.request.Request(url, data=json.dumps(payload).encode('utf-8'),
                    headers={'Content-Type':'application/json',
                             'Authorization':'Bearer '+cfg['access_token']}, method='POST'
                with urllib.request.urlopen(
                     request,
                     timeout=100,
                     context=ssl.create_default_context(cafile=certifi.where())
                ) as response:
                     result = json.loads(response.read().decode('utf-8'))
        
                answer = result.get('reply') or result.get('output_text')
                if not answer:
                    raise RuntimeError(result.get('error','Online service returned an empty reply.'))
                Clock.schedule_once(lambda dt: self.chat_result(answer, None, 'ONLINE'))
                return
            except Exception as exc:
                online_error = str(exc)

        if image_base64:
            error = 'Image understanding needs the online AI connection. Open Settings, enter the Worker access token, save, and test the connection. '
            if online_error:
                error += 'Online error: ' + online_error
            Clock.schedule_once(lambda dt: self.chat_result(None, error, 'ERROR'))
            return

        try:
            memory = '\n'.join('- '+str(x) for x in self.data.get('memories', [])[-30:])
            system = 'You are Izzy, a friendly and honest personal AI assistant. Use these saved memories when relevant:\n' + (memory or 'No saved memories.')
            payload = {'model':'local-model',
                'messages':[{'role':'system','content':system}]+history,
                'temperature':0.7,'max_tokens':400}
            request = urllib.request.Request('http://127.0.0.1:8080/v1/chat/completions',
                data=json.dumps(payload).encode('utf-8'),
                headers={'Content-Type':'application/json'})
            with urllib.request.urlopen(request, timeout=180) as response:
                result = json.loads(response.read().decode('utf-8'))
            answer = result['choices'][0]['message']['content']
            if online_error:
                answer += '\n\n(Online AI was unavailable; I answered using local Qwen.)'
            Clock.schedule_once(lambda dt: self.chat_result(answer, None, 'LOCAL'))
        except Exception as exc:
            message = 'I could not reach local Qwen in Termux on port 8080. Start llama-server in Termux, or set up the online Worker in Settings. '
            if online_error:
                message += 'Online connection error: ' + online_error + '. '
            message += 'Details: ' + str(exc)
            Clock.schedule_once(lambda dt: self.chat_result(None, message, 'ERROR'))

    def chat_result(self, answer, error, source):
        self.chat_busy = False
        self.status.text = 'â— ' + ('ONLINE AI' if source == 'ONLINE' else 'LOCAL ASSISTANT' if source == 'LOCAL' else 'NOT CONNECTED')
        if error:
            self.append_chat('Izzy', error)
            if self.orb:
                self.orb.set_mode('idle')
            if hasattr(self, 'voice_status'):
                self.voice_status.text = error
        else:
            self.chat_history.append({'role':'assistant','content':answer})
            self.append_chat('Izzy', answer)
            self.speak_reply(answer)
            if self.orb:
                self.orb.set_mode('speaking')
                Clock.schedule_once(lambda dt: self.orb.set_mode('idle') if self.orb else None, 4)

    def start_voice_input(self):
        if not ANDROID:
            self.popup('Voice unavailable', 'Voice input works in the installed Android APK.')
            return
        if self.orb:
            self.orb.set_mode('listening')
        try:
            request_permissions([Permission.RECORD_AUDIO], self._voice_permission_result)
            if hasattr(self, 'voice_status'):
                self.voice_status.text = 'Requesting microphone permissionâ€¦'
        except Exception as exc:
            self.tts_error = str(exc)
            if hasattr(self, 'voice_status'):
                self.voice_status.text = 'Could not request microphone permission: ' + str(exc)

    def _voice_permission_result(self, permissions, grant_results):
        try:
            granted = bool(grant_results) and all(bool(value) for value in grant_results)
            if not granted:
                Clock.schedule_once(lambda dt: self._set_voice_status('Microphone permission was denied. Enable it in Android Settings.'), 0)
                return
            Clock.schedule_once(lambda dt: self._launch_speech_recognizer(), 0)
        except Exception as exc:
            Clock.schedule_once(lambda dt: self._set_voice_status('Permission check failed: '+str(exc)), 0)

    def _set_voice_status(self, message):
        if hasattr(self, 'voice_status'):
            self.voice_status.text = str(message)

    def _launch_speech_recognizer(self):
        try:
            Intent = autoclass('android.content.Intent')
            RecognizerIntent = autoclass('android.speech.RecognizerIntent')
            intent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH)
            intent.putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            intent.putExtra(RecognizerIntent.EXTRA_PROMPT, 'Speak to Izzy')
            intent.putExtra(RecognizerIntent.EXTRA_LANGUAGE, 'en')
            intent.putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 1)
            self._set_voice_status('Listeningâ€¦ speak in the Android voice window.')
            mActivity.startActivityForResult(intent, 4242)
        except Exception as exc:
            self._set_voice_status('Could not open Android speech recognition: '+str(exc))

    def start_camera_input(self):
        if not ANDROID:
            self.popup('Camera unavailable', 'Camera capture is available in the Android APK.')
            return
        try:
            Intent = autoclass('android.content.Intent')
            intent = Intent('android.media.action.IMAGE_CAPTURE')
            if intent.resolveActivity(mActivity.getPackageManager()) is None:
                self.popup('Camera unavailable', 'No camera app is installed.')
                return
            mActivity.startActivityForResult(intent, 4243)
        except Exception as exc:
            self.popup('Camera error', str(exc))

    def on_activity_result(self, request_code, result_code, intent):
        Clock.schedule_once(lambda dt: self._handle_activity_result(request_code, result_code, intent), 0)

    def _handle_activity_result(self, request_code, result_code, intent):
        try:
            code = int(request_code)
            Activity = autoclass('android.app.Activity')
            if int(result_code) != int(Activity.RESULT_OK) or intent is None:
                if code == 4242:
                    self._set_voice_status('Speech was cancelled. Tap Speak to try again.')
                elif code == 4243:
                    self.popup('Camera', 'Photo capture was cancelled.')
                return
            if code == 4242:
                RecognizerIntent = autoclass('android.speech.RecognizerIntent')
                results = intent.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS)
                if results is None or results.size() == 0:
                    self._set_voice_status('Android returned no recognised words.')
                    return
                spoken = str(results.get(0)).strip()
                if spoken:
                    self.show_page('chat')
                    self.chat_input.text = spoken
                    self.send_chat()
                return
            if code == 4243:
                self._handle_camera_result(intent)
        except Exception as exc:
            self._set_voice_status('Android result error: '+str(exc))
            self.popup('Android result error', exc)

    def _handle_camera_result(self, intent):
        try:
            bitmap = intent.getParcelableExtra('data')
            if bitmap is None:
                self.popup('Camera', 'The camera returned no preview image. Try again.')
                return
            ByteArrayOutputStream = autoclass('java.io.ByteArrayOutputStream')
            Bitmap = autoclass('android.graphics.Bitmap')
            stream = ByteArrayOutputStream()
            bitmap.compress(Bitmap.CompressFormat.JPEG, 82, stream)
            java_bytes = stream.toByteArray()
            raw = bytes((int(java_bytes[i]) & 255) for i in range(len(java_bytes)))
            encoded = base64.b64encode(raw).decode('ascii')
            self.show_page('chat')
            self.send_chat(image_base64=encoded,
                message_override='Please look at this photo and describe what you can see.')
        except Exception as exc:
            self.popup('Camera error', str(exc))

    def save_connection_settings(self):
        cfg = self.data['settings']
        cfg['worker_url'] = self.worker_url_input.text.strip().rstrip('/')
        cfg['access_token'] = self.worker_token_input.text.strip()
        self.save()
        self.popup('Settings saved', 'The Worker connection details were saved in this appâ€™s private storage.')

    def toggle_online_ai(self):
        cfg = self.data['settings']
        cfg['online_enabled'] = not cfg.get('online_enabled', True)
        self.save()
        self.show_page('settings')

    def toggle_voice_replies(self):
        self.voice_replies = not self.voice_replies
        self.data['settings']['voice_replies'] = self.voice_replies
        self.save()
        self.show_page('settings' if self.current_page == 'settings' else 'voice')

    def test_online_connection(self):
        cfg = self.data['settings']
        url, token = cfg.get('worker_url','').rstrip('/'), cfg.get('access_token','')
        if not url or not token:
            self.popup('Online AI', 'Enter the Worker URL and access token, then save settings.')
            return
        def check():
            try:
                req = urllib.request.Request(url+'/health',
                    headers={'Authorization':'Bearer '+token})
                with urllib.request.urlopen(req, timeout=20) as response:
                    result = json.loads(response.read().decode('utf-8'))
                message = 'Connected: '+str(result.get('assistant','Izzy'))+' online.'
            except Exception as exc:
                message = 'Connection test failed: '+str(exc)
            Clock.schedule_once(lambda dt: self.popup('Online AI test', message), 0)
        threading.Thread(target=check, daemon=True).start()

    def open_android_app_settings(self):
        if not ANDROID:
            self.popup('Permissions', 'Open Android Settings > Apps > Izzy > Permissions.')
            return
        try:
            Intent = autoclass('android.content.Intent')
            Uri = autoclass('android.net.Uri')
            Settings = autoclass('android.provider.Settings')
            intent = Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS)
            intent.setData(Uri.parse('package:'+str(mActivity.getPackageName())))
            mActivity.startActivity(intent)
        except Exception as exc:
            self.popup('Android settings', str(exc))

    def open_wifi_settings(self):
        if not ANDROID:
            self.popup('Wi-Fi settings', 'Open your device settings to manage Wi-Fi.')
            return
        try:
            Intent = autoclass('android.content.Intent')
            Settings = autoclass('android.provider.Settings')
            mActivity.startActivity(Intent(Settings.ACTION_WIFI_SETTINGS))
        except Exception as exc:
            self.popup('Wi-Fi settings', str(exc))

    def adjust_volume(self, direction):
        if not ANDROID:
            self.popup('Volume', 'Volume controls are available on the Android device.')
            return
        try:
            Context = autoclass('android.content.Context')
            AudioManager = autoclass('android.media.AudioManager')
            audio = mActivity.getSystemService(Context.AUDIO_SERVICE)
            change = AudioManager.ADJUST_RAISE if direction > 0 else AudioManager.ADJUST_LOWER
            audio.adjustStreamVolume(AudioManager.STREAM_MUSIC, change, AudioManager.FLAG_SHOW_UI)
        except Exception as exc:
            self.popup('Volume control', str(exc))


if __name__ == '__main__':
    IzzyApp().run()