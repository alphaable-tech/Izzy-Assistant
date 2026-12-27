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


OPS = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod, ast.Pow: operator.pow,
    ast.USub: operator.neg, ast.UAdd: operator.pos
}
FUNCS = {n: getattr(math, n) for n in
         ('sqrt', 'sin', 'cos', 'tan', 'log', 'log10', 'exp', 'floor', 'ceil')}
FUNCS.update(abs=abs, round=round)
UNITS = {
    ('km', 'mi'): lambda v: v / 1.609344,
    ('mi', 'km'): lambda v: v * 1.609344,
    ('kg', 'lb'): lambda v: v / 0.45359237,
    ('lb', 'kg'): lambda v: v * 0.45359237,
    ('c', 'f'): lambda v: v * 9 / 5 + 32,
    ('f', 'c'): lambda v: (v - 32) * 5 / 9
}

BG = (0.035, 0.045, 0.085, 1)
PANEL = (0.075, 0.09, 0.15, 1)
ACCENT = (0.48, 0.34, 0.95, 1)
TEXT = (0.93, 0.94, 1, 1)
MUTED = (0.62, 0.67, 0.78, 1)


def safe_math(expr):
    def ev(node):
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return node.value
        if isinstance(node, ast.Name) and node.id in ('pi', 'e'):
            return getattr(math, node.id)
        if isinstance(node, ast.UnaryOp) and type(node.op) in OPS:
            return OPS[type(node.op)](ev(node.operand))
        if isinstance(node, ast.BinOp) and type(node.op) in OPS:
            left, right = ev(node.left), ev(node.right)
            if isinstance(node.op, ast.Pow):
                result = float(left) ** float(right)
                if not math.isfinite(result):
                    raise ValueError('Result is too large')
                return result
            return OPS[type(node.op)](left, right)
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id in FUNCS):
            return FUNCS[node.func.id](*(ev(arg) for arg in node.args))
        raise ValueError('Unsupported expression')
    return ev(ast.parse(expr.replace('^', '**'), mode='eval').body)


class IzzyApp(App):
    def build(self):
        self.title = 'Izzy'
        self.path = Path(self.user_data_dir) / 'izzy_memory.json'
        self.data = {
            'salt': '', 'admin_hash': '', 'notes': [], 'todos': [],
            'memories': [], 'name': 'Izzy',
            'phrases': {
                'french': {'hello': 'bonjour', 'thank you': 'merci',
                           'water': 'eau', 'yes': 'oui', 'no': 'non'},
                'spanish': {'hello': 'hola', 'thank you': 'gracias',
                            'water': 'agua', 'yes': 'sí', 'no': 'no'},
                'swahili': {'hello': 'habari', 'thank you': 'asante',
                            'water': 'maji', 'yes': 'ndiyo', 'no': 'hapana'}
            }
        }
        if self.path.exists():
            try:
                self.data.update(json.loads(self.path.read_text(encoding='utf-8')))
            except Exception:
                pass
        for key in ('notes', 'todos', 'memories'):
            self.data.setdefault(key, [])

        self.chat_history = []
        self.chat_busy = False

        self.root_box = BoxLayout(
            orientation='vertical', padding=dp(14), spacing=dp(10)
        )
        with self.root_box.canvas.before:
            Color(*BG)
            self.bg_rect = RoundedRectangle(
                pos=self.root_box.pos, size=self.root_box.size, radius=[0]
            )
        self.root_box.bind(pos=self._update_bg, size=self._update_bg)

        header = BoxLayout(size_hint_y=None, height=dp(58), spacing=dp(8))
        brand = BoxLayout(orientation='vertical', spacing=0)
        brand.add_widget(Label(
            text='IZZY', bold=True, color=TEXT, font_size='23sp',
            halign='left', valign='middle'
        ))
        brand.add_widget(Label(
            text='YOUR PERSONAL AI COMPANION', color=MUTED,
            font_size='9sp', halign='left', valign='top'
        ))
        header.add_widget(brand)
        self.header_status = Label(
            text='● LOCAL AI READY', color=(0.45, 0.85, 0.68, 1),
            font_size='10sp', size_hint_x=None, width=dp(112)
        )
        header.add_widget(self.header_status)
        self.root_box.add_widget(header)

        self.page_area = BoxLayout()
        self.root_box.add_widget(self.page_area)

        self.nav = GridLayout(
            cols=5, size_hint_y=None, height=dp(62), spacing=dp(5)
        )
        for label, page in (
            ('Home', 'home'), ('Chat', 'chat'), ('Memory', 'memory'),
            ('Tools', 'tools'), ('Voice', 'voice')
        ):
            button = Button(
                text=label, font_size='11sp', background_normal='',
                background_color=ACCENT if page == 'home' else PANEL,
                color=TEXT
            )
            button.bind(on_release=lambda _, p=page: self.show_page(p))
            self.nav.add_widget(button)
        self.root_box.add_widget(self.nav)
        self.show_page('home')
        return self.root_box

    def _update_bg(self, *_):
        self.bg_rect.pos = self.root_box.pos
        self.bg_rect.size = self.root_box.size

    def panel(self, orientation='vertical', **kwargs):
        box = BoxLayout(
            orientation=orientation, padding=dp(12), spacing=dp(8), **kwargs
        )
        with box.canvas.before:
            Color(*PANEL)
            rect = RoundedRectangle(
                pos=box.pos, size=box.size, radius=[dp(16)]
            )
        box.bind(
            pos=lambda widget, value: setattr(rect, 'pos', value),
            size=lambda widget, value: setattr(rect, 'size', value)
        )
        return box

    def heading(self, title, subtitle=''):
        wrap = BoxLayout(
            orientation='vertical', size_hint_y=None,
            height=dp(64), spacing=dp(3)
        )
        wrap.add_widget(Label(
            text=title, color=TEXT, bold=True, font_size='21sp',
            halign='left', valign='middle'
        ))
        if subtitle:
            wrap.add_widget(Label(
                text=subtitle, color=MUTED, font_size='11sp',
                halign='left', valign='top'
            ))
        return wrap

    def make_button(self, title, callback, accent=False):
        button = Button(
            text=title, size_hint_y=None, height=dp(48),
            font_size='14sp', background_normal='',
            background_color=ACCENT if accent else PANEL, color=TEXT
        )
        button.bind(on_release=lambda *_: callback())
        return button

    def show_page(self, page):
        self.current_page = page
        self.page_area.clear_widgets()
        for child in self.nav.children:
            child.background_color = PANEL
        index = {'home': 4, 'chat': 3, 'memory': 2, 'tools': 1, 'voice': 0}
        if page in index and len(self.nav.children) > index[page]:
            self.nav.children[index[page]].background_color = ACCENT

        if page == 'home':
            root = BoxLayout(orientation='vertical', spacing=dp(12))
            hero = self.panel(
                orientation='vertical', size_hint_y=None, height=dp(205)
            )
            hero.add_widget(Label(
                text='✦', color=ACCENT, font_size='36sp',
                size_hint_y=None, height=dp(48)
            ))
            hero.add_widget(Label(
                text='Hello, I’m Izzy', color=TEXT,
                bold=True, font_size='24sp'
            ))
            hero.add_widget(Label(
                text='Your friendly AI assistant', color=MUTED,
                font_size='13sp'
            ))
            hero.add_widget(Label(
                text='Offline brain: Qwen • Memory on this phone',
                color=(0.55, 0.85, 0.72, 1), font_size='11sp'
            ))
            root.add_widget(hero)
            root.add_widget(self.heading(
                'Your workspace', 'Everything you need, together.'
            ))
            tiles = GridLayout(
                cols=2, spacing=dp(9), size_hint_y=None, height=dp(170)
            )
            tile_data = [
                ('Chat', 'Talk to Izzy', lambda: self.show_page('chat')),
                ('Memory', f'{len(self.data["memories"])} saved memories',
                 lambda: self.show_page('memory')),
                ('Tools', 'Notes, tasks & calculator',
                 lambda: self.show_page('tools')),
                ('Voice', 'Voice features coming next',
                 lambda: self.show_page('voice'))
            ]
            for title, subtitle, callback in tile_data:
                tile = self.panel(orientation='vertical')
                tile.add_widget(Label(
                    text=title, color=TEXT, bold=True, font_size='16sp'
                ))
                tile.add_widget(Label(
                    text=subtitle, color=MUTED, font_size='10sp'
                ))
                tap = Button(
                    text='Open', size_hint_y=None, height=dp(32),
                    background_normal='', background_color=ACCENT, color=TEXT
                )
                tap.bind(on_release=lambda _, fn=callback: fn())
                tile.add_widget(tap)
                tiles.add_widget(tile)
            root.add_widget(tiles)
            root.add_widget(Label(
                text='Tip: in Chat, type remember: followed by something important.',
                color=MUTED, font_size='10sp',
                size_hint_y=None, height=dp(34)
            ))
            self.page_area.add_widget(root)

        elif page == 'chat':
            root = self.panel(orientation='vertical')
            root.add_widget(self.heading(
                'Chat with Izzy', 'Your local Qwen assistant'
            ))
            self.chat_scroll = ScrollView()
            self.chat_label = Label(
                text='[b]Izzy[/b]: Hi! I’m here. What would you like to talk about?\n\n',
                markup=True, color=TEXT, font_size='14sp',
                size_hint_y=None, halign='left', valign='top'
            )
            self.chat_label.bind(
                width=lambda widget, value:
                    setattr(widget, 'text_size', (value, None)),
                texture_size=lambda widget, value:
                    setattr(widget, 'height', value[1] + dp(18))
            )
            self.chat_scroll.add_widget(self.chat_label)
            root.add_widget(self.chat_scroll)
            row = BoxLayout(
                size_hint_y=None, height=dp(48), spacing=dp(6)
            )
            self.chat_input = TextInput(
                hint_text='Message Izzy...', multiline=False,
                size_hint_x=.78, font_size='14sp',
                background_color=(.12, .14, .21, 1),
                foreground_color=TEXT, cursor_color=TEXT
            )
            send = Button(
                text='Send', size_hint_x=.22, background_normal='',
                background_color=ACCENT, color=TEXT
            )
            send.bind(on_release=lambda *_: self.send_chat())
            self.chat_input.bind(
                on_text_validate=lambda *_: self.send_chat()
            )
            row.add_widget(self.chat_input)
            row.add_widget(send)
            root.add_widget(row)
            root.add_widget(Label(
                text='Save a fact: remember: my favourite colour is blue',
                color=MUTED, font_size='10sp',
                size_hint_y=None, height=dp(22)
            ))
            self.page_area.add_widget(root)

        elif page == 'memory':
            root = BoxLayout(orientation='vertical', spacing=dp(10))
            root.add_widget(self.heading(
                'Izzy’s memory', 'Facts saved on this phone'
            ))
            root.add_widget(self.make_button(
                '+ Add a memory',
                lambda: self.ask(
                    'Save a memory', 'What should Izzy remember?',
                    self._add_memory
                ),
                True
            ))
            memories = self.data.get('memories', [])
            if memories:
                scroll = ScrollView()
                listing = BoxLayout(
                    orientation='vertical', spacing=dp(7), size_hint_y=None
                )
                listing.bind(minimum_height=listing.setter('height'))
                for number, item in enumerate(memories, 1):
                    card = self.panel(
                        size_hint_y=None, height=dp(58)
                    )
                    card.add_widget(Label(
                        text=f'{number}. {item}', color=TEXT,
                        font_size='12sp', halign='left', valign='middle',
                        text_size=(dp(270), None)
                    ))
                    listing.add_widget(card)
                scroll.add_widget(listing)
                root.add_widget(scroll)
            else:
                empty = self.panel()
                empty.add_widget(Label(
                    text='No memories saved yet.\nChat with Izzy and type “remember: …”',
                    color=MUTED, halign='center'
                ))
                root.add_widget(empty)
            self.page_area.add_widget(root)

        elif page == 'tools':
            root = BoxLayout(orientation='vertical', spacing=dp(10))
            root.add_widget(self.heading(
                'Your tools', 'Useful everyday features'
            ))
            grid = GridLayout(cols=2, spacing=dp(8))
            tools = [
                ('Calculator', self.calculator),
                ('Unit converter', self.convert),
                ('Notes', self.notes_list_then_add),
                ('To-do list', self.todos),
                ('Translate', self.translate),
                ('Password generator', self.password),
                ('Admin setup', self.admin_setup),
                ('Help', self.help_popup)
            ]
            for title, callback in tools:
                grid.add_widget(self.make_button(title, callback))
            root.add_widget(grid)
            self.page_area.add_widget(root)

        elif page == 'voice':
            root = self.panel(orientation='vertical')
            root.add_widget(self.heading(
                'Voice with Izzy', 'Speak naturally and hear replies'
            ))
            root.add_widget(Label(
                text='🎙', font_size='48sp', color=ACCENT
            ))
            root.add_widget(Label(
                text='Voice input and spoken replies are not active yet.',
                color=TEXT, halign='center', font_size='14sp'
            ))
            root.add_widget(Label(
                text='For now, use Chat to talk to Izzy by typing.',
                color=MUTED, halign='center', font_size='11sp'
            ))
            self.page_area.add_widget(root)

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix('.tmp')
        temporary.write_text(
            json.dumps(self.data, indent=2, ensure_ascii=False),
            encoding='utf-8'
        )
        os.replace(temporary, self.path)

    def ask(self, title, hint, callback, default=''):
        box = BoxLayout(
            orientation='vertical', padding=dp(10), spacing=dp(8)
        )
        field = TextInput(
            text=default, hint_text=hint, multiline=False,
            size_hint_y=None, height=dp(48)
        )
        box.add_widget(field)
        row = BoxLayout(
            size_hint_y=None, height=dp(46), spacing=dp(8)
        )
        popup = Popup(
            title=title, content=box, size_hint=(.9, None), height=dp(190)
        )
        okay = Button(text='Save')
        cancel = Button(text='Cancel')
        okay.bind(on_release=lambda *_: (
            popup.dismiss(), callback(field.text.strip())
        ))
        cancel.bind(on_release=popup.dismiss)
        row.add_widget(okay)
        row.add_widget(cancel)
        box.add_widget(row)
        popup.open()

    def show(self, title, message):
        Popup(
            title=title, content=Label(text=str(message)),
            size_hint=(.88, .45)
        ).open()

    def help_popup(self):
        self.show(
            'Izzy help',
            'Chat: talk to your local Qwen model while llama-server is running '
            'in Termux on 127.0.0.1:8080.\n\n'
            'Memory: save facts using “remember: ...”.\n'
            'Tools: calculator, conversions, notes, tasks, translations and '
            'password generation.\n\n'
            'Voice and phone controls are not enabled in this build.'
        )

    def _append_chat(self, speaker, message):
        if hasattr(self, 'chat_label'):
            safe_message = str(message).replace('[', '(').replace(']', ')')
            self.chat_label.text += (
                f'[b]{speaker}[/b]: {safe_message}\n\n'
            )
            Clock.schedule_once(
                lambda dt: setattr(self.chat_scroll, 'scroll_y', 0), .1
            )

    def send_chat(self):
        message = self.chat_input.text.strip()
        if not message or self.chat_busy:
            return
        self.chat_input.text = ''
        self._append_chat('You', message)

        if message.lower().startswith('remember:'):
            fact = message[len('remember:'):].strip()
            if fact:
                self.data.setdefault('memories', []).append(fact)
                self.save()
                self._append_chat(
                    'Izzy', 'I’ve saved that in my memory on this phone.'
                )
            else:
                self._append_chat(
                    'Izzy', 'Tell me what you would like me to remember.'
                )
            return

        self.chat_busy = True
        self.header_status.text = '● THINKING…'
        self.chat_history.append({'role': 'user', 'content': message})
        history = self.chat_history[-12:]
        threading.Thread(
            target=self._local_chat_worker, args=(history,), daemon=True
        ).start()

    def _local_chat_worker(self, history):
        try:
            saved = self.data.get('memories', [])[-30:]
            memory_text = '\n'.join('- ' + str(item) for item in saved)
            system_text = (
                'You are Izzy, a friendly, helpful personal AI assistant. '
                'You are running locally and should be honest about your '
                'abilities. Use these saved memories when relevant:\n'
                + (memory_text if memory_text else 'No saved memories yet.')
            )
            payload = {
                'model': 'local-model',
                'messages': [
                    {'role': 'system', 'content': system_text}
                ] + history,
                'temperature': 0.7,
                'max_tokens': 350
            }
            request = urllib.request.Request(
                'http://127.0.0.1:8080/v1/chat/completions',
                data=json.dumps(payload).encode('utf-8'),
                headers={'Content-Type': 'application/json'}
            )
            with urllib.request.urlopen(request, timeout=180) as response:
                result = json.loads(response.read().decode('utf-8'))
            answer = result['choices'][0]['message']['content']
            Clock.schedule_once(
                lambda dt: self._local_chat_result(answer, None)
            )
        except Exception as error:
            error_text = str(error)
            Clock.schedule_once(
                lambda dt: self._local_chat_result(None, error_text)
        
