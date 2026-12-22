import asyncio
import base64
import io
import json
import threading
import tkinter as tk
from tkinter import messagebox
import mss
from PIL import Image
import pyautogui
import websockets

# Desativa o delay padrão do pyautogui para resposta rápida do mouse/teclado
pyautogui.PAUSE = 0
pyautogui.FAILSAFE = False

# Endereço fixo do seu servidor no Render (troque pelo seu endereço real)
SERVER_URL = "wss://goldmayer-ws.onrender.com"

class GoldMayerAgentApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Gold Mayer Suporte Remoto")
        self.root.geometry("380x280")
        self.root.resizable(False, False)
        self.root.configure(bg="#0f172a")

        self.running = False
        self.loop = None
        self.ws = None

        self._build_ui()

    def _build_ui(self):
        # Título
        tk.Label(
            self.root,
            text="GOLD MAYER",
            font=("Segoe UI", 16, "bold"),
            fg="#3b82f6",
            bg="#0f172a",
        ).pack(pady=(24, 2))

        tk.Label(
            self.root,
            text="Suporte Remoto Seguro • Uso Único",
            font=("Segoe UI", 9),
            fg="#94a3b8",
            bg="#0f172a",
        ).pack(pady=(0, 18))

        frame = tk.Frame(self.root, bg="#0f172a")
        frame.pack(padx=32, fill="x")

        # Campo Palavra-chave (único campo que a cliente vê)
        tk.Label(
            frame,
            text="Palavra-chave (fornecida pelo técnico):",
            font=("Segoe UI", 9, "bold"),
            fg="#cbd5e1",
            bg="#0f172a",
            anchor="w",
        ).pack(fill="x", pady=(0, 4))

        self.entry_token = tk.Entry(
            frame,
            font=("Segoe UI", 12, "bold"),
            bg="#1e293b",
            fg="#34d399",
            insertbackground="#f8fafc",
            relief="flat",
            justify="center",
        )
        self.entry_token.pack(fill="x", ipady=8, pady=(0, 16))
        self.entry_token.focus()
        # Campo Palavra-chave
        tk.Label(
            frame,
            text="Palavra-chave (fornecida pelo técnico):",
            font=("Segoe UI", 9, "bold"),
            fg="#cbd5e1",
            bg="#0f172a",
            anchor="w",
        ).pack(fill="x", pady=(0, 4))

        self.entry_token = tk.Entry(
            frame,
            font=("Segoe UI", 11, "bold"),
            bg="#1e293b",
            fg="#34d399",
            insertbackground="#f8fafc",
            relief="flat",
            justify="center",
        )
        self.entry_token.pack(fill="x", ipady=6, pady=(0, 16))

        # Status
        self.lbl_status = tk.Label(
            self.root,
            text="Aguardando liberação...",
            font=("Segoe UI", 9),
            fg="#94a3b8",
            bg="#0f172a",
        )
        self.lbl_status.pack(pady=(0, 12))

        # Botão Liberar / Encerrar
        self.btn_action = tk.Button(
            self.root,
            text="Liberar Acesso",
            font=("Segoe UI", 10, "bold"),
            bg="#2563eb",
            fg="white",
            activebackground="#1d4ed8",
            activeforeground="white",
            relief="flat",
            cursor="hand2",
            command=self.toggle_connection,
        )
        self.btn_action.pack(ipadx=28, ipady=8)

    def set_status(self, text, color="#94a3b8"):
        self.root.after(0, lambda: self.lbl_status.config(text=text, fg=color))

    def set_button(self, text, bg):
        self.root.after(0, lambda: self.btn_action.config(text=text, bg=bg))

    def toggle_connection(self):
        if self.running:
            self.stop_session()
        else:
            url = SERVER_URL
            token = self.entry_token.get().strip().upper()
            if not token:
                messagebox.showwarning(
                    "Campo obrigatório",
                    "Digite a palavra-chave fornecida pelo técnico."
                )
                return
            self.start_session(url, token)

    def start_session(self, url, token):
        self.running = True
        self.set_button("Encerrar Acesso", "#dc2626")
        self.set_status("Conectando ao suporte...", "#fbbf24")
        threading.Thread(target=self._run_async, args=(url, token), daemon=True).start()

    def stop_session(self):
        self.running = False
        self.set_button("Liberar Acesso", "#2563eb")
        self.set_status("Acesso encerrado.", "#94a3b8")

    def _run_async(self, url, token):
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        try:
            self.loop.run_until_complete(self._session_loop(url, token))
        except Exception as e:
            self.set_status(f"Erro: {str(e)[:45]}", "#f87171")
            self.running = False
            self.set_button("Liberar Acesso", "#2563eb")
        finally:
            self.loop.close()

    async def _session_loop(self, url, token):
        async with websockets.connect(url, max_size=2**23) as ws:
            self.ws = ws
            # Envia autenticação inicial
            await ws.send(json.dumps({"type": "AUTH", "role": "agent", "token": token}))
            auth_resp = json.loads(await ws.recv())

            if auth_resp.get("type") != "AUTH_OK":
                reason = auth_resp.get("reason", "Palavra-chave inválida ou já usada.")
                self.set_status(reason, "#f87171")
                self.running = False
                self.set_button("Liberar Acesso", "#2563eb")
                return

            self.set_status("● Conectado! O técnico está controlando a tela.", "#34d399")

            # Executa envio de tela e recebimento de comandos em paralelo
            await asyncio.gather(
                self._send_screen(ws),
                self._receive_commands(ws),
            )

    async def _send_screen(self, ws):
        with mss.mss() as sct:
            monitor = sct.monitors[1]  # Monitor principal
            while self.running:
                img = sct.grab(monitor)
                pil_img = Image.frombytes("RGB", img.size, img.bgra, "raw", "BGRX")
                # Reduz levemente para garantir fluidez e baixa latência
                pil_img.thumbnail((1280, 720), Image.Resampling.BILINEAR)

                buf = io.BytesIO()
                pil_img.save(buf, format="JPEG", quality=55)
                b64 = base64.b64encode(buf.getvalue()).decode("ascii")

                await ws.send(json.dumps({"type": "FRAME", "data": b64}))
                await asyncio.sleep(0.08)  # ~12 FPS fluidos para manutenção

    async def _receive_commands(self, ws):
        screen_w, screen_h = pyautogui.size()
        while self.running:
            try:
                raw = await ws.recv()
                msg = json.loads(raw)
                t = msg.get("type")

                if t == "SESSION_ENDED":
                    self.stop_session()
                    break

                # Converte coordenadas relativas (0..1) para a resolução real da cliente
                x = int(msg.get("x", 0) * screen_w)
                y = int(msg.get("y", 0) * screen_h)

                if t == "MOUSE_MOVE":
                    pyautogui.moveTo(x, y)
                elif t == "MOUSE_CLICK":
                    btn = msg.get("button", "left")
                    pyautogui.click(x, y, button=btn)
                elif t == "MOUSE_DBLCLICK":
                    pyautogui.doubleClick(x, y)
                elif t == "MOUSE_SCROLL":
                    pyautogui.scroll(int(msg.get("deltaY", 0)))
                elif t == "KEY_PRESS":
                    key = msg.get("key")
                    if key:
                        pyautogui.press(key)
                elif t == "TYPE_TEXT":
                    text = msg.get("text", "")
                    if text:
                        pyautogui.write(text, interval=0.01)
            except websockets.ConnectionClosed:
                self.stop_session()
                break

if __name__ == "__main__":
    root = tk.Tk()
    app = GoldMayerAgentApp(root)
    root.mainloop()
