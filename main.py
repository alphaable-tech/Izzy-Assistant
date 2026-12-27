import ast
import hashlib
import json
import math
import operator
import os
import secrets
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
from kivy.graphics import Color, RoundedRectangle

# Android voice support. These imports are only available in the Android APK.
try:
    from android.permissions import Permission, request_permissions
    from android.activity import bind as android_bind
    from android import mActivity
    from jnius import autoclass, PythonJavaClass, java_method
    ANDROID_VOICE = True
except Exception:
    ANDROID_VOICE = False

if ANDROID_VOICE:
    class _IzzyTTSInitListener(PythonJavaClass):
        __javainterfaces__ = ['android/speech/tts/TextToSpeech$OnInitListener']
        __javacontext__ = 'app'

        def __init__(self, app):
            super().__init__()
            self.app = app

@java_method('(I)V')
        def onInit(self, status):
            Clock.schedule_once(lambda dt: self.app._tts_initialized(status), 0)

BG = (0.035, 0.045, 0.085, 1)
PANEL = (0.075, 0.09, 0.15, 1)
ACCENT = (0.48, 0.34, 0.95, 1)
TEXT = (0.93, 0.94, 1, 1)
MUTED = (0.62, 0.67, 0.78, 1)

OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
       ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv,
       ast.Mod: operator.mod, ast.USub: operator.neg, ast.UAdd: operator.pos}
FUNCS = {n: getattr(math, n) for n in
         ('sqrt', 'sin', 'cos', 'tan', 'log', 'log10', 'exp', 'floor', 'ceil')}
FUNCS.update(abs=abs, round=round)


def safe_math(expression):
    def evaluate(node):
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return node.value
        if isinstance(node, ast.Name) and node.id in ('pi', 'e'):
            return getattr(math, node.id)
        if isinstance(node, ast.UnaryOp) and type(node.op) in OPS:
            return OPS[type(node.op)](evaluate(node.operand))
        if isinstance(node, ast.BinOp) and type(node.op) in OPS:
            return OPS[type(node.op)](evaluate(node.left), evaluate(node.right))
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id in FUNCS):
            return FUNCS[node.func.id](*(evaluate(arg) for arg in node.args))
        raise ValueError('Unsupported calculation')
    result = evaluate(ast.parse(expression.replace('^', '**'), mode='eval').body)
    if isinstance(result, (int, float)) and not math.isfinite(result):
        raise ValueError('Result is not finite')
    return result


class IzzyApp(App):
    def on_start(self):
        if ANDROID_VOICE:
            try:
                # Bind on the UI thread as required by python-for-android.
                android_bind(on_activity_result=self.on_activity_result)
                self._init_android_tts()
            except Exception as exc:
                self.voice_error = str(exc)

    def _init_android_tts(self):
        try:
            TextToSpeech = autoclass('android.speech.tts.TextToSpeech')
            self._tts_class = TextToSpeech
            self.tts_listener = _IzzyTTSInitListener(self)
            self.tts = TextToSpeech(mActivity, self.tts_listener)
        except Exception as exc:
            self.tts = None
            self.voice_error = str(exc)

    def _tts_initialized(self, status):
        try:
            if status == self._tts_class.SUCCESS:
                Locale = autoclass('java.util.Locale')
                self.tts.setLanguage(Locale.getDefault())
                self.tts_ready = True
                if hasattr(self, 'voice_status'):
                    self.voice_status.text = 'Spoken replies are ready.'
            else:
                self.tts_ready = False
                if hasattr(self, 'voice_status'):
                    self.voice_status.text = 'Android text-to-speech is unavailable.'
        except Exception as exc:
            self.tts_ready = False
            self.voice_error = str(exc)

    def speak_reply(self, text):
        if not self.voice_replies or not ANDROID_VOICE or not self.tts_ready:
            return
        try:
            self.tts.speak(str(text), self._tts_class.QUEUE_FLUSH, None, 'izzy_reply')
        except Exception as exc:
            self.voice_error = str(exc)

    def start_voice_input(self):
        if not ANDROID_VOICE:
            self.popup_message('Voice unavailable',
                               'Voice input is available in the Android APK, not the desktop preview.')
            return
        try:
            self.voice_status.text = 'Requesting microphone permission…'
            request_permissions([Permission.RECORD_AUDIO], self._voice_permission_result)
        except Exception as exc:
            self.voice_status.text = 'Could not request microphone permission: ' + str(exc)

    def _voice_permission_result(self, permissions, grant_results):
        try:
            granted = bool(grant_results) and all(bool(value) for value in grant_results)
            if not granted:
                self.voice_status.text = 'Microphone permission was not granted. Enable it in Android Settings.'
                return
            self._launch_speech_recognizer()
        except Exception as exc:
            self.voice_status.text = 'Permission check failed: ' + str(exc)

    def _launch_speech_recognizer(self):
        try:
            Intent = autoclass('android.content.Intent')
            RecognizerIntent = autoclass('android.speech.RecognizerIntent')
            intent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH)
            intent.putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL,
                            RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            intent.putExtra(RecognizerIntent.EXTRA_PROMPT, 'Speak to Izzy')
            intent.putExtra(RecognizerIntent.EXTRA_LANGUAGE, 'en')
            intent.putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 1)
            self.voice_status.text = 'Listening… speak in the Android voice window.'
            mActivity.startActivityForResult(intent, 4242)
        except Exception as exc:
            self.voice_status.text = ('Could not open Android speech recognition. '
                                      'Check that a speech service is installed. ' + str(exc))

    def on_activity_result(self, request_code, result_code, intent):
        if int(request_code) != 4242:
            return
        try:
            Activity = autoclass('android.app.Activity')
            if int(result_code) != int(Activity.RESULT_OK) or intent is None:
                self.voice_status.text = 'Voice input cancelled. You can try again.'
                return
            RecognizerIntent = autoclass('android.speech.RecognizerIntent')
            results = intent.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS)
            if results is None or results.size() == 0:
                self.voice_status.text = 'I did not catch that. Please try again.'
                return
            spoken_text = str(results.get(0))
            self.show_page('chat')
            self.chat_input.text = spoken_text
            self.send_chat()
        except Exception as exc:
            if hasattr(self, 'voice_status'):
                self.voice_status.text = 'Could not read voice result: ' + str(exc)

    def build(self):
        self.title = 'Izzy'
        self.path = Path(self.user_data_dir) / 'izzy_memory.json'
        self.data = {'memories': [], 'notes': [], 'todos': [],
                     'salt': '', 'admin_hash': ''}
        try:
            if self.path.exists():
                self.data.update(json.loads(self.path.read_text(encoding='utf-8')))
        except Exception:
            pass
        for key in ('memories', 'notes', 'todos'):
            self.data.setdefault(key, [])
        self.chat_history = []
        self.chat_busy = False
        self.voice_replies = True
        self.tts = None
        self.tts_ready = False
        self.voice_error = ''

        self.root_box = BoxLayout(orientation='vertical', padding=dp(12), spacing=dp(8))
        with self.root_box.canvas.before:
            Color(*BG)
            self.bg_rect = RoundedRectangle(pos=self.root_box.pos,
                                            size=self.root_box.size, radius=[0])
        self.root_box.bind(pos=self.update_bg, size=self.update_bg)
        header = BoxLayout(size_hint_y=None, height=dp(54))
        header.add_widget(Label(text='IZZY', color=TEXT, bold=True, font_size='24sp'))
        self.status = Label(text='● LOCAL ASSISTANT', color=(.45, .85, .68, 1),
                            font_size='10sp')
        header.add_widget(self.status)
        self.root_box.add_widget(header)
        self.page_area = BoxLayout()
        self.root_box.add_widget(self.page_area)
        self.nav = GridLayout(cols=5, size_hint_y=None, height=dp(54), spacing=dp(4))
        self.pages = ('Home', 'Chat', 'Memory', 'Tools', 'Voice')
        for page in self.pages:
            b = Button(text=page, font_size='11sp', color=TEXT,
                       background_normal='', background_color=PANEL)
            b.bind(on_release=lambda _, p=page.lower(): self.show_page(p))
            self.nav.add_widget(b)
        self.root_box.add_widget(self.nav)
        self.show_page('home')
        return self.root_box

    def update_bg(self, *_):
        self.bg_rect.pos = self.root_box.pos
        self.bg_rect.size = self.root_box.size

    def panel(self, orientation='vertical', **kwargs):
        box = BoxLayout(orientation=orientation, padding=dp(10),
                        spacing=dp(8), **kwargs)
        with box.canvas.before:
            Color(*PANEL)
            rect = RoundedRectangle(pos=box.pos, size=box.size, radius=[dp(14)])
        box.bind(pos=lambda w, v: setattr(rect, 'pos', v),
                 size=lambda w, v: setattr(rect, 'size', v))
        return box

    def heading(self, title, subtitle=''):
        box = BoxLayout(orientation='vertical', size_hint_y=None,
                        height=dp(65), spacing=dp(2))
        box.add_widget(Label(text=title, color=TEXT, bold=True,
                             font_size='21sp', halign='left'))
        if subtitle:
            box.add_widget(Label(text=subtitle, color=MUTED,
                                 font_size='11sp', halign='left'))
        return box

    def button(self, text, callback, accent=False):
        b = Button(text=text, size_hint_y=None, height=dp(44),
                   background_normal='', background_color=ACCENT if accent else PANEL,
                   color=TEXT, font_size='13sp')
        b.bind(on_release=lambda *_: callback())
        return b

    def show_page(self, page):
        self.page_area.clear_widgets()
        self.current_page = page
        for i, child in enumerate(self.nav.children):
            child.background_color = ACCENT if self.pages[4-i].lower() == page else PANEL

        if page == 'home':
            root = BoxLayout(orientation='vertical', spacing=dp(12))
            hero = self.panel(size_hint_y=None, height=dp(205))
            hero.add_widget(Label(text='✦', color=ACCENT, font_size='38sp'))
            hero.add_widget(Label(text='Hello, I’m Izzy', color=TEXT,
                                  bold=True, font_size='24sp'))
            hero.add_widget(Label(text='Your friendly AI assistant',
                                  color=MUTED, font_size='13sp'))
            hero.add_widget(Label(text='Offline brain: Qwen • Memory on this phone',
                                  color=(.55, .85, .72, 1), font_size='11sp'))
            root.add_widget(hero)
            root.add_widget(self.heading('Your workspace', 'Choose where to begin'))
            grid = GridLayout(cols=2, spacing=dp(8))
            for name, desc, target in (
                ('Chat', 'Talk to Izzy', 'chat'),
                ('Memory', f'{len(self.data["memories"])} saved facts', 'memory'),
                ('Tools', 'Notes, tasks, calculator', 'tools'),
                ('Voice', 'Speak and hear replies', 'voice')):
                tile = self.panel()
                tile.add_widget(Label(text=name, color=TEXT, bold=True))
                tile.add_widget(Label(text=desc, color=MUTED, font_size='10sp'))
                tile.add_widget(self.button('Open', lambda p=target: self.show_page(p), True))
                grid.add_widget(tile)
            root.add_widget(grid)
            self.page_area.add_widget(root)

        elif page == 'chat':
            root = self.panel()
            root.add_widget(self.heading('Chat with Izzy', 'Local Qwen model via Termux'))
            self.chat_scroll = ScrollView()
            self.chat_label = Label(text='[b]Izzy[/b]: Hi! What would you like to talk about?\n\n',
                                    markup=True, color=TEXT, font_size='14sp',
                                    size_hint_y=None, halign='left', valign='top')
            self.chat_label.bind(width=lambda w, v: setattr(w, 'text_size', (v, None)),
                                 texture_size=lambda w, v: setattr(w, 'height', v[1]+dp(20)))
            self.chat_scroll.add_widget(self.chat_label)
            root.add_widget(self.chat_scroll)
            row = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(5))
            self.chat_input = TextInput(hint_text='Message Izzy...', multiline=False,
                                        foreground_color=TEXT, background_color=(.12,.14,.21,1))
            mic = Button(text='🎙', background_normal='', background_color=PANEL,
                         color=TEXT, size_hint_x=.18)
            mic.bind(on_release=lambda *_: self.start_voice_input())
            send = Button(text='Send', background_normal='', background_color=ACCENT,
                          color=TEXT, size_hint_x=.22)
            send.bind(on_release=lambda *_: self.send_chat())
            self.chat_input.bind(on_text_validate=lambda *_: self.send_chat())
            row.add_widget(self.chat_input)
            row.add_widget(mic)
            row.add_widget(send)
            root.add_widget(row)
            root.add_widget(Label(text='Save a fact with: remember: my favourite colour is blue',
                                  color=MUTED, font_size='10sp', size_hint_y=None,
                                  height=dp(24)))
            self.page_area.add_widget(root)

        elif page == 'memory':
            root = BoxLayout(orientation='vertical', spacing=dp(8))
            root.add_widget(self.heading('Izzy’s memory', 'Saved privately on this phone'))
            root.add_widget(self.button('+ Add memory',
                lambda: self.ask('Add memory', 'What should Izzy remember?', self.add_memory), True))
            listing = BoxLayout(orientation='vertical', size_hint_y=None, spacing=dp(6))
            listing.bind(minimum_height=listing.setter('height'))
            for i, item in enumerate(self.data['memories'], 1):
                listing.add_widget(Label(text=f'{i}. {item}', color=TEXT,
                                         size_hint_y=None, height=dp(42),
                                         halign='left', text_size=(dp(300), None)))
            scroll = ScrollView()
            scroll.add_widget(listing)
            root.add_widget(scroll)
            self.page_area.add_widget(root)

        elif page == 'tools':
            root = BoxLayout(orientation='vertical', spacing=dp(8))
            root.add_widget(self.heading('Your tools', 'Everyday utilities'))
            grid = GridLayout(cols=2, spacing=dp(7))
            for name, action in (
                ('Calculator', self.calculator), ('Unit converter', self.convert),
                ('Notes', self.notes), ('To-do list', self.todos),
                ('Translate', self.translate), ('Password generator', self.password),
                ('Admin setup', self.admin_setup), ('Help', self.help_popup)):
                grid.add_widget(self.button(name, action))
            root.add_widget(grid)
            self.page_area.add_widget(root)

        elif page == 'voice':
            root = self.panel()
            root.add_widget(self.heading('Voice with Izzy',
                'Tap to speak; Izzy can read her AI replies aloud.'))
            root.add_widget(Label(text='🎙', font_size='48sp', color=ACCENT))
            self.voice_status = Label(
                text='Tap Speak to Izzy and allow microphone access when Android asks.',
                color=TEXT, halign='center', valign='middle')
            root.add_widget(self.voice_status)
            root.add_widget(self.button('Speak to Izzy', self.start_voice_input, True))
            toggle_text = 'Voice replies: ON' if self.voice_replies else 'Voice replies: OFF'
            root.add_widget(self.button(toggle_text, self.toggle_voice_replies))
            root.add_widget(Label(
                text='This version uses tap-to-talk. A hands-free wake phrase is a separate upgrade.',
                color=MUTED, halign='center'))
            self.page_area.add_widget(root)

    def toggle_voice_replies(self):
        self.voice_replies = not self.voice_replies
        self.show_page('voice')

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix('.tmp')
        temp.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), encoding='utf-8')
        os.replace(temp, self.path)

    def popup_message(self, title, message):
        Popup(title=title, content=Label(text=str(message)),
              size_hint=(.88, .42)).open()

    def ask(self, title, hint, callback):
        content = BoxLayout(orientation='vertical', padding=dp(10), spacing=dp(8))
        field = TextInput(hint_text=hint, multiline=False, size_hint_y=None, height=dp(46))
        content.add_widget(field)
        row = BoxLayout(size_hint_y=None, height=dp(44))
        popup = Popup(title=title, content=content, size_hint=(.9, None), height=dp(170))
        ok = Button(text='Save')
        cancel = Button(text='Cancel')
        ok.bind(on_release=lambda *_: (popup.dismiss(), callback(field.text.strip())))
        cancel.bind(on_release=popup.dismiss)
        row.add_widget(ok)
        row.add_widget(cancel)
        content.add_widget(row)
        popup.open()

    def add_memory(self, value):
        if value:
            self.data['memories'].append(value)
            self.save()
            self.popup_message('Memory saved', 'Izzy will be able to use this memory.')
            self.show_page('memory')

    def append_chat(self, who, message):
        if hasattr(self, 'chat_label'):
            safe = str(message).replace('[', '(').replace(']', ')')
            self.chat_label.text += f'[b]{who}[/b]: {safe}\n\n'
            Clock.schedule_once(lambda dt: setattr(self.chat_scroll, 'scroll_y', 0), .1)

    def send_chat(self):
        message = self.chat_input.text.strip()
        if not message or self.chat_busy:
            return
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
        self.status.text = '● THINKING…'
        self.chat_history.append({'role': 'user', 'content': message})
        threading.Thread(target=self.local_chat_worker,
                         args=(self.chat_history[-12:].copy(),), daemon=True).start()

    def local_chat_worker(self, history):
        try:
            memories = '\n'.join('- ' + str(x) for x in self.data.get('memories', [])[-30:])
            system = ('You are Izzy, a friendly and honest personal AI assistant. '
                      'Use these saved memories when relevant:\n' + (memories or 'No saved memories.'))
            payload = {'model': 'local-model',
                       'messages': [{'role': 'system', 'content': system}] + history,
                       'temperature': .7, 'max_tokens': 350}
            request = urllib.request.Request(
                'http://127.0.0.1:8080/v1/chat/completions',
                data=json.dumps(payload).encode(),
                headers={'Content-Type': 'application/json'})
            with urllib.request.urlopen(request, timeout=180) as response:
                result = json.loads(response.read().decode())
            answer = result['choices'][0]['message']['content']
            Clock.schedule_once(lambda dt: self.chat_result(answer, None))
        except Exception as exc:
            error = str(exc)
            Clock.schedule_once(lambda dt: self.chat_result(None, error))

    def chat_result(self, answer, error):
        self.chat_busy = False
        self.status.text = '● LOCAL ASSISTANT'
        if error:
            self.append_chat('Izzy', 'I could not reach the local AI server. Please make sure llama-server is running in Termux on port 8080. Details: ' + error)
        else:
            self.chat_history.append({'role': 'assistant', 'content': answer})
            self.append_chat('Izzy', answer)
            self.speak_reply(answer)

    def calculator(self):
        self.ask('Calculator', 'Example: sqrt(81) + 5 * 2',
                 lambda value: self.popup_message('Result',
                     safe_math(value) if value else 'Enter a calculation.'))

    def convert(self):
        def run(value):
            try:
                parts = value.lower().replace(' to ', ' ').split()
                number, source, target = float(parts[0]), parts[1], parts[2]
                conversions = {
                    ('km','mi'): lambda x:x/1.609344, ('mi','km'):lambda x:x*1.609344,
                    ('kg','lb'):lambda x:x/0.45359237, ('lb','kg'):lambda x:x*0.45359237,
                    ('c','f'):lambda x:x*9/5+32, ('f','c'):lambda x:(x-32)*5/9}
                result = conversions[(source,target)](number)
                self.popup_message('Conversion', f'{number:g} {source} = {result:.4g} {target}')
            except Exception:
                self.popup_message('Converter', 'Use: 10 km mi, 5 kg lb, or 20 c f')
        self.ask('Unit converter', 'Example: 10 km mi', run)

    def notes(self):
        def add(value):
            if value:
                self.data['notes'].append(value)
                self.save()
                self.popup_message('Note saved', value)
        self.ask('New note', 'Write your note', add)

    def todos(self):
        def add(value):
            if value:
                self.data['todos'].append({'task': value, 'done': False})
                self.save()
                self.popup_message('Task added', value)
        self.ask('Add task', 'What do you need to do?', add)

    def translate(self):
        def run(value):
            try:
                language, phrase = value.split(':', 1)
                dictionary = {
                    'swahili': {'hello':'habari','thank you':'asante','water':'maji','yes':'ndiyo','no':'hapana'},
                    'spanish': {'hello':'hola','thank you':'gracias','water':'agua','yes':'sí','no':'no'},
                    'french': {'hello':'bonjour','thank you':'merci','water':'eau','yes':'oui','no':'non'}}
                result = dictionary[language.strip().lower()].get(phrase.strip().lower(), 'Phrase not in the small offline dictionary.')
                self.popup_message('Translation', result)
            except Exception:
                self.popup_message('Translate', 'Use language: phrase, e.g. swahili: hello')
        self.ask('Translate', 'Example: swahili: hello', run)

    def password(self):
        value = secrets.token_urlsafe(16)
        self.popup_message('Generated password', value)

    def admin_setup(self):
        def set_password(value):
            if len(value) < 6:
                self.popup_message('Admin setup', 'Use at least 6 characters.')
                return
            salt = secrets.token_hex(16)
            digest = hashlib.pbkdf2_hmac('sha256', value.encode(),
                                         bytes.fromhex(salt), 200000).hex()
            self.data.update(salt=salt, admin_hash=digest)
            self.save()
            self.popup_message('Admin setup', 'Admin password saved securely as a hash.')
        self.ask('Set admin password', 'At least 6 characters', set_password)

    def help_popup(self):
        self.popup_message('Izzy help',
            'Chat uses your local Qwen model while llama-server is running in Termux at 127.0.0.1:8080. '
            'Use remember: followed by a fact to save it. Memory is stored on this phone. '
            'Tools include calculator, unit conversion, notes, tasks, simple offline translation and password generation. '
            'Voice input uses Android speech recognition and spoken replies use Android text-to-speech. '
            'Tap-to-talk is available; hands-free wake phrase, camera vision, online AI and device controls are separate upgrades.')


if __name__ == '__main__':
    IzzyApp().run()