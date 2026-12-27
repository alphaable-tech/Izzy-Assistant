import ast, hashlib, hmac, json, math, operator, os, secrets, time, threading, urllib.request
from kivy.clock import Clock
from pathlib import Path
from kivy.app import App
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.gridlayout import GridLayout
from kivy.uix.label import Label
from kivy.uix.textinput import TextInput
from kivy.uix.button import Button
from kivy.uix.scrollview import ScrollView
from kivy.uix.popup import Popup

OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
       ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod,
       ast.Pow: operator.pow, ast.USub: operator.neg, ast.UAdd: operator.pos}
FUNCS = {n: getattr(math, n) for n in ('sqrt','sin','cos','tan','log','log10','exp','floor','ceil')}
FUNCS.update(abs=abs, round=round)
UNITS = {('km','mi'):lambda v:v/1.609344,('mi','km'):lambda v:v*1.609344,
         ('kg','lb'):lambda v:v/0.45359237,('lb','kg'):lambda v:v*0.45359237,
         ('c','f'):lambda v:v*9/5+32,('f','c'):lambda v:(v-32)*5/9}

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
        if isinstance(n,ast.Call) and isinstance(n.func,ast.Name) and n.func.id in FUNCS:
            return FUNCS[n.func.id](*(ev(a) for a in n.args))
        raise ValueError('Unsupported expression')
    return ev(ast.parse(expr.replace('^','**'),mode='eval').body)

class IzzyApp(App):
    def build(self):
        self.title='Izzy'
        self.path=Path(self.user_data_dir)/'izzy_memory.json'
        self.data={'salt':'','admin_hash':'','notes':[],'todos':[],'memories':[],'phrases':{
            'french':{'hello':'bonjour','thank you':'merci','water':'eau','yes':'oui','no':'non'},
            'spanish':{'hello':'hola','thank you':'gracias','water':'agua','yes':'sí','no':'no'},
            'swahili':{'hello':'habari','thank you':'asante','water':'maji','yes':'ndiyo','no':'hapana'}},'name':'Izzy'}
        if self.path.exists():
            try: self.data.update(json.loads(self.path.read_text()))
            except Exception: pass
        self.data.setdefault('memories', [])
        self.root_box=BoxLayout(orientation='vertical',padding=dp(14),spacing=dp(9))
        self.root_box.add_widget(Label(text='[b]IZZY[/b]\nYour personal assistant',markup=True,font_size='25sp',size_hint_y=None,height=dp(75)))
        self.status=Label(text='Ready. Choose a tool below.',size_hint_y=None,height=dp(32))
        self.root_box.add_widget(self.status)
        grid=GridLayout(cols=2,spacing=dp(8),size_hint_y=None,height=dp(250))
        for title,fn in [('Chat with Izzy',self.chat),('Calculator',self.calculator),('Convert units',self.convert),('Notes',self.notes),('To-do list',self.todos),('Translate',self.translate),('Password',self.password),('Help',self.help_popup),('Admin setup',self.admin_setup)]:
            b=Button(text=title,font_size='16sp'); b.bind(on_release=lambda _,f=fn:f()); grid.add_widget(b)
        self.root_box.add_widget(grid)
        self.root_box.add_widget(Label(text='Izzy keeps notes and tasks on this device.',font_size='12sp',size_hint_y=None,height=dp(30)))
        return self.root_box
    def save(self):
        self.path.parent.mkdir(parents=True,exist_ok=True)
        tmp=self.path.with_suffix('.tmp'); tmp.write_text(json.dumps(self.data,indent=2)); os.replace(tmp,self.path)
    def ask(self,title,hint,callback,default=''):
        box=BoxLayout(orientation='vertical',padding=dp(10),spacing=dp(8))
        field=TextInput(text=default,hint_text=hint,multiline=False,size_hint_y=None,height=dp(48))
        box.add_widget(field)
        row=BoxLayout(size_hint_y=None,height=dp(46),spacing=dp(8))
        pop=Popup(title=title,content=box,size_hint=(.9,None),height=dp(190))
        ok=Button(text='Continue'); cancel=Button(text='Cancel')
        ok.bind(on_release=lambda *_:(pop.dismiss(),callback(field.text.strip())))
        cancel.bind(on_release=pop.dismiss); row.add_widget(ok); row.add_widget(cancel); box.add_widget(row); pop.open()
    def show(self,title,msg):
        Popup(title=title,content=Label(text=str(msg)),size_hint=(.88,.45)).open()
    def calculator(self):
        self.ask('Calculator','Example: sqrt(144)+5',lambda s:self._calc(s))
    def _calc(self,s):
        try:self.show('Result',f'{safe_math(s):.12g}')
        except Exception as e:self.show('Calculator',f'Could not calculate: {e}')
    def convert(self):
        self.ask('Unit conversion','Example: 10 km mi',self._convert)
    def _convert(self,s):
        try:
            v,a,b=s.lower().split(); self.show('Conversion',f'{v} {a} = {UNITS[a,b](float(v)):.4g} {b}')
        except Exception:self.show('Conversion','Supported: km/mi, kg/lb, c/f. Example: 10 km mi')
    def notes(self):
        self.ask('Add a note','Write your note',self._add_note)
    def _add_note(self,s):
        if not s:return
        self.data['notes'].append(s); self.save(); self.status.text='Note saved.'
        self.show('Notes',f'Saved note #{len(self.data["notes"])}')
        self.notes_list()
    def notes_list(self):
        self.show('Your notes','\n'.join(f'{i}. {n}' for i,n in enumerate(self.data['notes'],1)) or 'No notes yet.')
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
            lang,phrase=s.lower().split(' ',1); result=self.data['phrases'].get(lang,{}).get(phrase,'Not in Izzy’s phrase list yet.')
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
        salt=secrets.token_hex(16); digest=hashlib.pbkdf2_hmac('sha256',pw.encode(),bytes.fromhex(salt),200000).hex()
        self.data.update(salt=salt,admin_hash=digest); self.save(); self.show('Admin','Admin password saved securely.')

    def chat(self):
        self.chat_history = []
        self.chat_busy = False
        box = BoxLayout(orientation='vertical', padding=dp(8), spacing=dp(8))
        self.chat_log = TextInput(
            text="Izzy: Hello! I'm ready to chat offline.\n\n"
                 "To save a memory, type: remember: your fact here\n\n",
            readonly=True, multiline=True, font_size='14sp'
        )
        box.add_widget(self.chat_log)
        row = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(6))
        self.chat_input = TextInput(
            hint_text="Message Izzy...", multiline=False,
            size_hint_x=.78, font_size='15sp'
        )
        send = Button(text='Send', size_hint_x=.22)
        send.bind(on_release=lambda *_: self.send_chat())
        self.chat_input.bind(on_text_validate=lambda *_: self.send_chat())
        row.add_widget(self.chat_input)
        row.add_widget(send)
        box.add_widget(row)
        self.chat_popup = Popup(
            title='Chat with Izzy - Offline',
            content=box, size_hint=(.96, .92)
        )
        self.chat_popup.open()

    def _append_chat(self, speaker, message):
        self.chat_log.text += f'{speaker}: {message}\n\n'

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
                self._append_chat('Izzy', "I've saved that in my memory on this phone.")
            else:
                self._append_chat('Izzy', "Tell me what you'd like me to remember.")
            return

        self.chat_busy = True
        self.status.text = 'Izzy is thinking...'
        history = list(self.chat_history)
        history.append({'role': 'user', 'content': message})
        self.chat_history = history
        threading.Thread(
            target=self._local_chat_worker,
            args=(history,),
            daemon=True
        ).start()

    def _local_chat_worker(self, history):
        try:
            saved = self.data.get('memories', [])[-30:]
            memory_text = '\n'.join('- ' + str(item) for item in saved)
            system_text = (
                "You are Izzy, a friendly, helpful personal AI assistant. "
                "You are running locally and should be honest about your abilities. "
                "Use these saved memories when they are relevant:\n"
                + (memory_text if memory_text else "No saved memories yet.")
            )
            payload = {
                'model': 'local-model',
                'messages': [{'role': 'system', 'content': system_text}] + history[-12:],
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
            Clock.schedule_once(lambda dt: self._local_chat_result(answer, None))
        except Exception as error:
            message = str(error)
            Clock.schedule_once(lambda dt: self._local_chat_result(None, message))

    def _local_chat_result(self, answer, error):
        self.chat_busy = False
        self.status.text = 'Ready.'
        if error:
            self._append_chat(
                'Izzy',
                "I couldn't reach my offline AI server. Please make sure "
                "Termux is still running llama-server on port 8080. "
                "Details: " + error
            )
            return
        self.chat_history.append({'role': 'assistant', 'content': answer})
        self.chat_history = self.chat_history[-12:]
        self._append_chat('Izzy', answer)

    def help_popup(self):
        self.show('Izzy help','Chat: open Chat with Izzy while Termux llama-server is running\nSave memory: type remember: followed by a fact\nCalculator: sqrt(144)+5\nConvert: 10 km mi, 5 kg lb, 20 c f\nNotes: save and view notes\nTo-do: add and view tasks\nTranslate: swahili thank you\nPassword: generate a secure password\nYour data is stored locally on this phone.')

if __name__=='__main__': IzzyApp().run()
