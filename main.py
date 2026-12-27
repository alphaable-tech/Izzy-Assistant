import ast, hashlib, hmac, json, math, operator, os, secrets, threading, urllib.request, time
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

OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
       ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod,
       ast.Pow: operator.pow, ast.USub: operator.neg, ast.UAdd: operator.pos}
FUNCS = {n: getattr(math, n) for n in ('sqrt','sin','cos','tan','log','log10','exp','floor','ceil')}
FUNCS.update(abs=abs, round=round)
UNITS = {('km','mi'):lambda v:v/1.609344,('mi','km'):lambda v:v*1.609344,
         ('kg','lb'):lambda v:v/0.45359237,('lb','kg'):lambda v:v*0.45359237,
         ('c','f'):lambda v:v*9/5+32,('f','c'):lambda v:(v-32)*5/9}

BG = (0.035, 0.045, 0.085, 1)
PANEL = (0.075, 0.09, 0.15, 1)
ACCENT = (0.48, 0.34, 0.95, 1)
TEXT = (0.93, 0.94, 1, 1)
MUTED = (0.62, 0.67, 0.78, 1)

def safe_math(expr):
    def ev(n):
        if isinstance(n, ast.Constant) and type(n.value) in (int,float): return n.value
        if isinstance(n, ast.Name) and n.id in ('pi','e'): return getattr(math,n.id)
        if isinstance(n, ast.UnaryOp) and type(n.op) in OPS: return OPS[type(n.op)](ev(n.operand))
        if isinstance(n, ast.BinOp) and type(n.op) in OPS:
            a,b=ev(n.left),ev(n.right)
            if isinstance(n.op,ast.Pow):
                r=float(a)**float(b)
                if not math.isfinite(r): raise ValueError('Result is too large')
                return r
            return OPS[type(n.op)](a,b)
        if isinstance(n, ast.Call) and isinstance(n.func,ast.Name) and n.func.id in FUNCS:
            return FUNCS[n.func.id](*(ev(a) for a in n.args))
        raise ValueError('Unsupported expression')
    return ev(ast.parse(expr.replace('^','**'),mode='eval').body)

class IzzyApp(App):
    def build(self):
        self.title = 'Izzy'
        self.path = Path(self.user_data_dir) / 'izzy_memory.json'
        self.data = {'salt':'','admin_hash':'','notes':[],'todos':[],'memories':[],
            'phrases':{
                'french':{'hello':'bonjour','thank you':'merci','water':'eau','yes':'oui','no':'non'},
                'spanish':{'hello':'hola','thank you':'gracias','water':'agua','yes':'sí','no':'no'},
                'swahili':{'hello':'habari','thank you':'asante','water':'maji','yes':'ndiyo','no':'hapana'}},
            'name':'Izzy'}
        if self.path.exists():
            try: self.data.update(json.loads(self.path.read_text()))
            except Exception: pass
        self.data.setdefault('memories', [])
        self.chat_history = []
        self.chat_busy = False

        self.root_box = BoxLayout(orientation='vertical', padding=dp(14), spacing=dp(10))
        with self.root_box.canvas.before:
            Color(*BG)
            self.bg_rect = RoundedRectangle(pos=self.root_box.pos, size=self.root_box.size, radius=[0])
        self.root_box.bind(pos=self._update_bg, size=self._update_bg)

        header = BoxLayout(size_hint_y=None, height=dp(58), spacing=dp(8))
        brand = BoxLayout(orientation='vertical', spacing=0)
        brand.add_widget(Label(text='IZZY', bold=True, color=TEXT, font_size='23sp',
                               halign='left', valign='middle'))
        brand.add_widget(Label(text='YOUR PERSONAL AI COMPANION', color=MUTED,
                               font_size='9sp', halign='left', valign='top'))
        header.add_widget(brand)
        self.header_status = Label(text='● LOCAL AI READY', color=(0.45,0.85,0.68,1),
                                   font_size='10sp', size_hint_x=None, width=dp(112))
        header.add_widget(self.header_status)
        self.root_box.add_widget(header)

        self.page_area = BoxLayout()
        self.root_box.add_widget(self.page_area)
        nav = GridLayout(cols=5, size_hint_y=None, height=dp(62), spacing=dp(5))
        for label, page in [('Home','home'),('Chat','chat'),('Memory','memory'),('Tools','tools'),('Voice','voice')]:
            b = Button(text=label, font_size='11sp', background_normal='',
                       background_color=ACCENT if page == 'home' else PANEL,
                       color=TEXT)
            b.bind(on_release=lambda _, p=page: self.show_page(p))
            nav.add_widget(b)
        self.nav = nav
        self.root_box.add_widget(nav)
        self.show_page('home')
        return self.root_box

    def _update_bg(self, *_):
        self.bg_rect.pos = self.root_box.pos
        self.bg_rect.size = self.root_box.size

    def panel(self, orientation='vertical', **kwargs):
        box = BoxLayout(orientation=orientation, padding=dp(12), spacing=dp(8), **kwargs)
        with box.canvas.before:
            Color(*PANEL)
            rect = RoundedRectangle(pos=box.pos, size=box.size, radius=[dp(16)])
        box.bind(pos=lambda w, p: setattr(rect, 'pos', p),
                 size=lambda w, s: setattr(rect, 'size', s))
        return box

    def heading(self, title, subtitle=''):
        wrap = BoxLayout(orientation='vertical', size_hint_y=None, height=dp(64), spacing=dp(3))
        wrap.add_widget(Label(text=title, color=TEXT, bold=True, font_size='21sp',
                              halign='left', valign='middle'))
        if subtitle:
            wrap.add_widget(Label(text=subtitle, color=MUTED, font_size='11sp',
                                  halign='left', valign='top'))
        return wrap

    def make_button(self, title, fn, accent=False):
        b = Button(text=title, size_hint_y=None, height=dp(48), font_size='14sp',
                   background_normal='', background_color=ACCENT if accent else PANEL,
                   color=TEXT)
        b.bind(on_release=lambda *_: fn())
        return b

    def show_page(self, page):
        self.current_page = page
        self.page_area.clear_widgets()
        for child in self.nav.children:
            child.background_color = PANEL
        # Children are stored in reverse visual order by GridLayout.
        nav_index = {'home':4, 'chat':3, 'memory':2, 'tools':1, 'voice':0}.get(page,4)
        if len(self.nav.children) > nav_index:
            self.nav.children[nav_index].background_color = ACCENT

        if page == 'home':
            root = BoxLayout(orientation='vertical', spacing=dp(12))
            hero = self.panel(orientation='vertical', size_hint_y=None, height=dp(205))
            hero.add_widget(Label(text='✦', color=ACCENT, font_size='36sp', size_hint_y=None, height=dp(48)))
            hero.add_widget(Label(text='Hello, I’m Izzy', color=TEXT, bold=True, font_size='24sp'))
            hero.add_widget(Label(text='Your friendly AI assistant', color=MUTED, font_size='13sp'))
            hero.add_widget(Label(text='Offline brain: Qwen • Memory on this phone', color=(0.55,0.85,0.72,1), font_size='11sp'))
            root.add_widget(hero)
            root.add_widget(self.heading('Your workspace', 'Everything you need, together.'))
            tiles = GridLayout(cols=2, spacing=dp(9), size_hint_y=None, height=dp(170))
            for title, sub, fn in [
                ('Chat','Talk to Izzy',lambda:self.show_page('chat')),
                ('Memory',f'{len(self.data.get("memories",[]))} saved memories',lambda:self.show_page('memory')),
                ('Tools','Notes, tasks & calculator',lambda:self.show_page('tools')),
                ('Voice','Voice features coming next',lambda:self.show_page('voice'))]:
                tile = self.panel(orientation='vertical')
                tile.add_widget(Label(text=title, color=TEXT, bold=True, font_size='16sp'))
                tile.add_widget(Label(text=sub, color=MUTED, font_size='10sp'))
                tap = Button(text='Open', size_hint_y=None, height=dp(32), background_normal='',
                             background_color=ACCENT, color=TEXT)
                tap.bind(on_release=lambda _, f=fn:f())
                tile.add_widget(tap)
                tiles.add_widget(tile)
            root.add_widget(tiles)
            root.add_widget(Label(text='Tip: in Chat, type  remember:  followed by something important.',
                                  color=MUTED, font_size='10sp', size_hint_y=None, height=dp(34)))
            self.page_area.add_widget(root)

        elif page == 'chat':
            root = self.panel(orientation='vertical')
            root.add_widget(self.heading('Chat with Izzy', 'Your local Qwen assistant'))
            self.chat_scroll = ScrollView()
            self.chat_label = Label(text='[b]Izzy[/b]: Hi! I’m here. What would you like to talk about?\n\n',
                markup=True, color=TEXT, font_size='14sp', size_hint_y=None,
                halign='left', valign='top')
            self.chat_label.bind(width=lambda w, v: setattr(w, 'text_size', (v, None)),
                                 texture_size=lambda w, v: setattr(w, 'height', v[1]+dp(18)))
            self.chat_scroll.add_widget(self.chat_label)
            root.add_widget(self.chat_scroll)
            row = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(6))
            self.chat_input = TextInput(hint_text='Message Izzy...', multiline=False,
                size_hint_x=.78, font_size='14sp', background_color=(.12,.14,.21,1),
                foreground_color=TEXT, cursor_color=TEXT)
            send = Button(text='Send', size_hint_x=.22, background_normal='',
                          background_color=ACCENT, color=TEXT)
            send.bind(on_release=lambda *_: self.send_chat())
            self.chat_input.bind(on_text_validate=lambda *_: self.send_chat())
            row.add_widget(self.chat_input); row.add_widget(send)
            root.add_widget(row)
            root.add_widget(Label(text='Save a fact: remember: my favourite colour is blue',
                                  color=MUTED, font_size='10sp', size_hint_y=None, height=dp(22)))
            self.page_area.add_widget(root)

        elif page == 'memory':
            root = BoxLayout(orientation='vertical', spacing=dp(10))
            root.add_widget(self.heading('Izzy’s memory', 'Facts saved on this phone'))
            add = self.make_button('+ Add a memory', lambda:self.ask('Save a memory','What should Izzy remember?',self._add_memory), True)
            root.add_widget(add)
            memories = self.data.get('memories', [])
            if memories:
                scroll = ScrollView()
                listing = BoxLayout(orientation='vertical', spacing=dp(7), size_hint_y=None)
                listing.bind(minimum_height=listing.setter('height'))
                for i, item in enumerate(memories, 1):
                    card = self.panel(size_hint_y=None, height=dp(58))
                    card.add_widget(Label(text=f'{i}. {item}', color=TEXT, font_size='12sp',
                                          halign='left', valign='middle', text_size=(dp(270),None)))
                    listing.add_widget(card)
                scroll.add_widget(listing); root.add_widget(scroll)
            else:
                empty = self.panel()
                empty.add_widget(Label(text='No memories saved yet.\nChat with Izzy and type “remember: …”',
                                       color=MUTED, halign='center'))
                root.add_widget(empty)
            self.page_area.add_widget(root)

        elif page == 'tools':
            root = BoxLayout(orientation='vertical', spacing=dp(10))
            root.add_widget(self.heading('Your tools', 'Useful everyday features'))
            grid = GridLayout(cols=2, spacing=dp(8))
            for title, fn in [('Calculator',self.calculator),('Unit converter',self.convert),
                              ('Notes',self.notes_list_then_add),('To-do list',self.todos),
                              ('Translate',self.translate),('Password generator',self.password),
                              ('Admin setup',self.admin_setup),('Help',self.help_popup)]:
                grid.add_widget(self.make_button(title, fn))
            root.add_widget(grid)
            self.page_area.add_widget(root)

        elif page == 'voice':
            root = self.panel(orientation='vertical')
            root.add_widget(self.heading('Voice with Izzy', 'Speak naturally and hear replies'))
            root.add_widget(Label(text='🎙', font_size='48sp', color=ACCENT))
            root.add_widget(Label(text='Voice input and spoken replies are the next feature to build.\nThey are not active in this version yet.',
                                  color=TEXT, halign='center', font_size='14sp'))
            root.add_widget(Label(text='For now, use Chat to talk to Izzy by typing.',
                                  color=MUTED, halign='center', font_size='11sp'))
            self.page_area.add_widget(root)

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix('.tmp')
        tmp.write_text(json.dumps(self.data, indent=2))
        os.replace(tmp, self.path)

    def ask(self, title, hint, callback, default=''):
        box = BoxLayout(orientation='vertical', padding=dp(10), spacing=dp(8))
        field = TextInput(text=default, hint_text=hint, multiline=False,
                          size_hint_y=None, height=dp(48))
        box.add_widget(field)
        row = BoxLayout(size_hint_y=None, height=dp(46), spacing=dp(8))
        pop = Popup(title=title, content=box, size_hint=(.9,None), height=dp(190))
        ok = Button(text='Save')
        cancel = Button(text='Cancel')
        ok.bind(on_release=lambda *_:(pop.dismiss(), callback(field.text.strip())))
        cancel.bind(on_release=pop.dismiss)
        row.add_widget(ok); row.add_widget(cancel); box.add_widget(row); pop.open()

    def show(self, title, msg):
        Popup(title=title, content=Label(text=str(msg)), size_hint=(.88,.45)).open()

    def _append_chat(self, speaker, message):
        if hasattr(self, 'chat_label'):
            self.chat_label.text += f'[b]{speaker}[/b]: {message}\n\n'
            Clock.schedule_once(lambda dt: setattr(self.chat_scroll, 'scroll_y', 0), .1)

    def send_chat(self):
        message = self.chat_input.text.strip()
        if not message or self.chat_busy: return
        self.chat_input.text = ''
        self._append_chat('You', message)
        if message.lower().startswith('remember:'):
            fact = message[len('remember:'):].strip()
            if fact:
                self.data.setdefault('memories', []).append(fact)
                self.save()
                self._append_chat('Izzy', 'I’ve saved that in my memory on this phone.')
            else:
                self._append_chat('Izzy', 'Tell me what you would like me to remember.')
            return
        self.chat_busy = True
        self.header_status.text = '● THINKING…'
        self.chat_history.append({'role':'user','content':message})
        history = self.chat_history[-12:]
        threading.Thread(target=self._local_chat_worker, args=(history,), daemon=True).start()

    def _local_chat_worker(self, history):
        try:
            saved = self.data.get('memories', [])[-30:]
            memory_text = '\n'.join('- ' + str(item) for item in saved)
            system_text = ("You are Izzy, a friendly, helpful personal AI assistant. "
                "You are running locally and should be honest about your abilities. "
                "Use these saved memories when relevant:\n" +
                (memory_text if memory_text else "No saved memories yet."))
            payload = {'model':'local-model',
                'messages':[{'role':'system','content':system_text}] + history,
                'temperature':0.7,'max_tokens':350}
            request = urllib.request.Request('http://127.0.0.1:8080/v1/chat/completions',
                data=json.dumps(payload).encode('utf-8'),
                headers={'Content-Type':'application/json'})
            with urllib.request.urlopen(request, timeout=180) as response:
                result = json.loads(response.read().decode('utf-8'))
            answer = result['choices'][0]['message']['content']
            Clock.schedule_once(lambda dt:self._local_chat_result(answer, None))
        except Exception as error:
            message = str(error)
            Clock.schedule_once(lambda dt:self._local_chat_result(None, message))

    def _local_chat_result(self, answer, error):
        self.chat_busy = False
        self.header_status.text = '● LOCAL AI READY'
        if error:
            self._append_chat('Izzy', 'I could not reach my offline AI server. Please keep Termux llama-server running on port 8080. Details: ' + error)
            return
        self.chat_history.append({'role':'assistant','content':answer})
        self.chat_history = self.chat_history[-12:]
        self._append_chat('Izzy', answer)

    def _add_memory(self, text):
        if text:
            self.data.setdefault('memories', []).append(text)
            self.save()
            self.show_page('memory')

    def calculator(self):
        self.ask('Calculator','Example: sqrt(144)+5',self._calc)
    def _calc(self,s):
        try:self.show('Result',f'{safe_math(s):.12g}')
        except Exception as e:self.show('Calculator',f'Could not calculate: {e}')
    def convert(self):
        self.ask('Unit conversion','Example: 10 km mi',self._convert)
    def _convert(self,s):
        try:
            v,a,b=s.lower().split()
            self.show('Conversion',f'{v} {a} = {UNITS[a,b](float(v)):.4g} {b}')
        except Exception:self.show('Conversion','Supported: km/mi, kg/lb, c/f. Example: 10 km mi')
    def notes(self):
        self.ask('Add a note','Write your note',self._add_note)
    def _add_note(self,s):
        if not s:return
        self.data['notes'].append(s); self.save()
        self.show('Notes',f'Saved note #{len(self.data["notes"])}')
    def notes_list_then_add(self):
        notes = '\n'.join(f'{i}. {n}' for i,n in enumerate(self.data['notes'],1)) or 'No notes saved yet.'
        self.show('Your notes', notes)
        self.notes()
    def todos(self):
        options='\n'.join(f'{i}. {t}' for i,t in enumerate(self.data['todos'],1)) or 'No open tasks.'
        self.show('To-do list',options)
        self.ask('Add a task','Task description',self._add_todo)
    def _add_todo(self,s):
        if s:self.data['todos'].append(s); self.save(); self.show('To-do','Task added.')
    def translate(self):
        self.ask('Translate','Example: swahili thank you',self._translate)
    def _translate(self,s):
        try:
            lang,phrase=s.lower().split(' ',1)
            result=self.data['phrases'].get(lang,{}).get(phrase,'Not in Izzy’s phrase list yet.')
            self.show('Translation',result)
        except ValueError:self.show('Translate','Enter a language and phrase, e.g. swahili hello.')
    def password(self):
        self.ask('Password generator','Length (8–128)',self._password,'16')
    def _password(self,s):
        try:
            n=int(s)
            if not 8<=n<=128: raise ValueError()
            chars='abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789!@#$%^&*-_'
            self.show('Generated password',''.join(secrets.choice(chars) for _ in range(n)))
        except Exception:self.show('Password','Choose a length from 8 to 128.')
    def admin_setup(self):
        self.ask('Set admin password','At least 6 characters',self._set_admin)
    def _set_admin(self,pw):
        if len(pw)<6:self.show('Admin','Password must be at least 6 characters.'); return
        salt=secrets.token_hex(16)
        digest=hashlib.pbkdf2_hmac('sha256',pw.encode(),bytes.fromhex(salt),200000).hex()
        self.data.update(salt=salt,ad
