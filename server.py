"""
GoldMayer Suporte Remoto - servidor relay (WebSocket).

Este arquivo roda no Render. Ele NAO captura tela nem controla mouse:
ele apenas pareia o painel do tecnico com o agente do cliente pelo
mesmo codigo (palavra-chave) e repassa as mensagens entre os dois.

Protocolo:
  1. Cada lado conecta e envia {"type": "AUTH", "role": "agent"|"panel",
     "token": "RIO-476"}  (role "painel"/"operator"/"viewer" tambem aceito)
  2. O relay responde {"type": "AUTH_OK", ...} para os dois quando pareados.
     Se o codigo ja tiver os dois lados, responde {"type": "AUTH_ERROR",
     "reason": "..."} e fecha.
  3. Depois disso, toda mensagem de um lado e repassada ao outro, sem
     alteracao: FRAME (tela do agente -> painel) e comandos de mouse,
     scroll e teclado (painel -> agente).
  4. Quando um lado desconecta, o outro recebe {"type": "SESSION_ENDED"}.

Seguranca: o codigo e a chave da sessao. Um codigo aceita no maximo um
agente e um painel. Use codigos de uso unico gerados pelo painel.
"""

import asyncio
import json
import os

import websockets
from websockets.asyncio.server import serve

# token -> {"agent": websocket|None, "panel": websocket|None}
rooms = {}

AGENT_ROLES = {"agent", "agente", "client", "cliente"}
PANEL_ROLES = {"panel", "painel", "operator", "operador", "viewer", "tecnico"}


def normalize_token(value):
    return str(value or "").strip().upper()


def normalize_role(value):
    role = str(value or "").strip().lower()
    if role in AGENT_ROLES:
        return "agent"
    if role in PANEL_ROLES:
        return "panel"
    return None


async def send_json(ws, payload):
    try:
        await ws.send(json.dumps(payload))
    except websockets.ConnectionClosed:
        pass


async def handle(ws):
    token = None
    role = None
    peer_role = None
    try:
        # Primeira mensagem: AUTH com role e token.
        try:
            raw = await asyncio.wait_for(ws.recv(), timeout=30)
        except asyncio.TimeoutError:
            await send_json(ws, {"type": "AUTH_ERROR",
                                 "reason": "Tempo esgotado aguardando autenticacao."})
            return

        try:
            auth = json.loads(raw)
        except (ValueError, TypeError):
            auth = {}

        if auth.get("type") != "AUTH":
            await send_json(ws, {"type": "AUTH_ERROR",
                                 "reason": "Primeira mensagem deve ser AUTH."})
            return

        role = normalize_role(auth.get("role"))
        token = normalize_token(auth.get("token") or auth.get("code")
                                or auth.get("palavra_chave"))
        if role is None or not token:
            await send_json(ws, {"type": "AUTH_ERROR",
                                 "reason": "Codigo invalido ou expirado."})
            return

        room = rooms.setdefault(token, {"agent": None, "panel": None})
        if room[role] is not None:
            await send_json(ws, {"type": "AUTH_ERROR",
                                 "reason": "Este codigo ja esta em uso."})
            return

        room[role] = ws
        peer_role = "panel" if role == "agent" else "agent"
        print(f"[relay] {role} entrou na sala {token}", flush=True)

        # Avisa os dois lados quando o par estiver completo.
        if room[peer_role] is not None:
            await send_json(ws, {"type": "AUTH_OK", "role": role,
                                 "token": token, "paired": True})
            await send_json(room[peer_role],
                            {"type": "AUTH_OK", "role": peer_role,
                             "token": token, "paired": True})
            print(f"[relay] sala {token} pareada", flush=True)
        else:
            # Agente espera o AUTH_OK para comecar a enviar a tela;
            # painel pode receber AUTH_OK ja e aguardar o agente.
            # Para nao travar nenhum dos dois, confirmamos a entrada
            # e avisamos de novo quando o par chegar.
            await send_json(ws, {"type": "AUTH_OK", "role": role,
                                 "token": token, "paired": False})

        # Repassa tudo para o outro lado, sem interpretar.
        async for message in ws:
            peer = room.get(peer_role)
            if peer is None:
                continue  # par ainda nao chegou; descarta (ex.: FRAME)
            try:
                await peer.send(message)
            except websockets.ConnectionClosed:
                break

    except websockets.ConnectionClosed:
        pass
    finally:
        if token and role:
            room = rooms.get(token)
            if room is not None:
                if room.get(role) is ws:
                    room[role] = None
                peer = room.get(peer_role) if peer_role else None
                if peer is not None:
                    await send_json(peer, {"type": "SESSION_ENDED"})
                if room["agent"] is None and room["panel"] is None:
                    rooms.pop(token, None)
            print(f"[relay] {role} saiu da sala {token}", flush=True)


async def health_check(connection, request):
    # Responde HTTP simples para health check do Render;
    # requisicoes WebSocket seguem o fluxo normal.
    if "upgrade" not in request.headers.get("Connection", "").lower():
        return connection.respond(200, "GoldMayer relay OK\n")
    return None


async def main():
    port = int(os.environ.get("PORT", "10000"))
    async with serve(handle, "0.0.0.0", port,
                     max_size=8 * 1024 * 1024,
                     process_request=health_check):
        print(f"[relay] escutando em 0.0.0.0:{port}", flush=True)
        await asyncio.Future()  # roda para sempre


if __name__ == "__main__":
    asyncio.run(main())
