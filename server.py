import socket
import threading
import os
import json
import re
from datetime import datetime

SERVER = "0.0.0.0"
PORT = 5000
ADDR = (SERVER,PORT)
FORMAT = 'utf-8'
DISCONNECT_MESSAGE = "/quit"
USER_DATA_FILE = "users.json"

MAX_MSG_LENGTH = 500     
MAX_USERNAME_LENGTH = 20    
USERNAME_REGEX = re.compile(r"^[A-Za-z0-9_-]{3,20}$") 
TIMEOUT_SECONDS = 300     
DEFAULT_ROOM = "general"  

json_lock = threading.Lock()
clients = {}
clients_lock = threading.Lock()


def is_valid_username(name):
    return bool(USERNAME_REGEX.match(name))


def load_users():
    if os.path.exists(USER_DATA_FILE):
        with open(USER_DATA_FILE, "r", encoding=FORMAT) as file:
            return json.load(file)
    return {}


def save_users(users):
    with open(USER_DATA_FILE, "w", encoding=FORMAT) as file:
        json.dump(users, file, indent=4, ensure_ascii=False)


def send(conn, message):
    try:
        conn.sendall(message.encode(FORMAT))
    except OSError:
        pass


def broadcast(message, sender_conn=None, room=None):
    with clients_lock:
        for pseudo, info in clients.items():
            if info["conn"] == sender_conn:
                continue
            if room is not None and info.get("room") != room:
                continue
            send(info["conn"], message)

ROLE_LEVEL = {"user": 0, "moderator": 1, "admin": 2}


def get_role(username):
    with clients_lock:
        info = clients.get(username)
        return info["role"] if info else "user"


def set_role_in_file(target, new_role):
    with json_lock:
        users = load_users()
        if target in users:
            users[target]["role"] = new_role
            save_users(users)


def handle_moderation(command, parts, conn, username):
    caller_role = get_role(username)

    needs_admin = command in ("/ban", "/unban", "/setmodo", "/remmodo", "/setadmin", "/remadmin")
    min_level = ROLE_LEVEL["admin"] if needs_admin else ROLE_LEVEL["moderator"]
    if ROLE_LEVEL[caller_role] < min_level:
        send(conn, "Permission refusée.")
        return

    if len(parts) < 2:
        send(conn, f"Usage : {command} <pseudo>")
        return
    target = parts[1]

    if target == username:
        send(conn, "Vous ne pouvez pas vous cibler vous-même.")
        return

    if command == "/ban":
        with json_lock:
            users = load_users()
            users.setdefault(target, {"role": "user", "muted": False, "last_seen": ""})
            users[target]["banned"] = True
            save_users(users)
        kick_connection(target, "Vous avez été banni.")
        broadcast(f"{target} a été banni par {username}.")
        return
    if command == "/unban":
        with json_lock:
            users = load_users()
            if target in users:
                users[target]["banned"] = False
                save_users(users)
        send(conn, f"{target} a été débanni.")
        return

    role_changes = {
        "/setmodo": "moderator",
        "/remmodo": "user",
        "/setadmin": "admin",
        "/remadmin": "user",
    }
    if command in role_changes:
        new_role = role_changes[command]
        set_role_in_file(target, new_role)
        with clients_lock:
            if target in clients:
                clients[target]["role"] = new_role
        broadcast(f"{target} est maintenant {new_role} (par {username}).")
        return

    with clients_lock:
        target_info = clients.get(target)
    if target_info is None:
        send(conn, f"{target} n'est pas connecté.")
        return

    if command == "/kick":
        kick_connection(target, "Vous avez été expulsé.")
        broadcast(f"{target} a été expulsé par {username}.")
    elif command == "/mute":
        with clients_lock:
            clients[target]["muted"] = True
        with json_lock:
            users = load_users()
            if target in users:
                users[target]["muted"] = True
                save_users(users)
        broadcast(f"{target} a été rendu muet par {username}.")
    elif command == "/unmute":
        with clients_lock:
            clients[target]["muted"] = False
        with json_lock:
            users = load_users()
            if target in users:
                users[target]["muted"] = False
                save_users(users)
        broadcast(f"{target} peut de nouveau parler (par {username}).")


def kick_connection(target, reason):
    with clients_lock:
        info = clients.get(target)
    if info:
        send(info["conn"], reason)
        try:
            info["conn"].close()
        except OSError:
            pass


def handle_commands(msg, conn, username):
    parts = msg.split(" ")
    command = parts[0]

    if command == "/time":
        conn.sendall(datetime.now().strftime("%H:%M:%S").encode(FORMAT))
    elif command == "/nick":    
        if len(parts) <2:
            conn.sendall("Usage : /nick <nouveau_pseudo>".encode(FORMAT))
            return
        
        new_name = parts[1]

        with clients_lock:
            if new_name in clients:
                send(conn, f"Le pseudo {new_name} est déjà pris.")
                return
            clients[new_name] = clients.pop(username)
        broadcast(f"{username} s'appelle maintenant {new_name}")
        return new_name
    elif command == "/msg":
        if len(parts) < 3:
            conn.sendall("Usage : /msg <pseudo> <message>".encode(FORMAT))
            return
        destinataire = parts[1]
        contenu = " ".join(parts[2:])
        with clients_lock:
            dest = clients.get(destinataire)
            dest_conn = dest["conn"] if dest else None
        if dest_conn is None:
            send(conn, f"Utilisateur {destinataire} introuvable.")
            return
        send(dest_conn, f"[privé de {username}] {contenu}")
        send(conn, f"[privé à {destinataire}] {contenu}")
    elif command == "/list":
        with clients_lock:
            noms = ", ".join(f"{n} ({i['role']})" for n, i in clients.items())
        send(conn, f"Connectés : {noms}")
    elif command == "/help":
        send(conn, "Commandes : /time /nick /msg /list /ping /clear /help /quit "
                   "| salons : /join <salon> /leave /rooms "
                   "| modo+ : /kick /mute /unmute | admin : /ban /unban /setmodo /remmodo /setadmin")
    elif command == "/ping":
        send(conn, "__PONG__")
    elif command == "/clear":
        send(conn, "__CLEAR__")
    elif command == "/join":
        if len(parts) < 2 or not is_valid_username(parts[1]):
            send(conn, "Usage : /join <salon> (3-20 caractères)")
            return
        new_room = parts[1]
        with clients_lock:
            old_room = clients[username]["room"]
            clients[username]["room"] = new_room
        broadcast(f"{username} a quitté le salon.", conn, room=old_room)
        broadcast(f"{username} a rejoint le salon.", conn, room=new_room)
        send(conn, f"Vous êtes maintenant dans le salon '{new_room}'.")
    elif command == "/leave":
        with clients_lock:
            old_room = clients[username]["room"]
            clients[username]["room"] = DEFAULT_ROOM
        broadcast(f"{username} a quitté le salon.", conn, room=old_room)
        send(conn, f"Vous êtes revenu dans le salon '{DEFAULT_ROOM}'.")
    elif command == "/rooms":
        with clients_lock:
            rooms = {}
            for info in clients.values():
                r = info.get("room", DEFAULT_ROOM)
                rooms[r] = rooms.get(r, 0) + 1
        liste = ", ".join(f"{r} ({n})" for r, n in rooms.items())
        send(conn, f"Salons actifs : {liste}")
    elif command in ("/kick", "/ban", "/unban", "/mute", "/unmute",
                     "/setmodo", "/remmodo", "/setadmin", "/remadmin"):
        handle_moderation(command, parts, conn, username)
    else:
        send(conn, f"Commande inconnue : {command}")

def handle_client(conn, addr):
    print(f"[SERVER] New connection : {addr}")
    conn.settimeout(TIMEOUT_SECONDS)
    first_message = True
    username = None
    try:
        while True:
            try:
                data = conn.recv(1024)
            except socket.timeout:
                send(conn, "Déconnexion : inactivité trop longue.")
                break
            if not data:
                break
            msg = data.decode(FORMAT, errors="ignore").strip()
            if not msg:
                continue
            if len(msg) > MAX_MSG_LENGTH:
                send(conn, f"Message trop long (max {MAX_MSG_LENGTH} caractères).")
                continue
            print(f"[{addr}] {msg}")

            if msg == DISCONNECT_MESSAGE:
                conn.sendall(f"[{addr}] Disconnect.".encode(FORMAT))
                break

            if first_message:
                if not is_valid_username(msg):
                    send(conn, "Pseudo invalide (3-20 caractères : lettres, chiffres, _ ou -).")
                    break
                heure = datetime.now().strftime("%H:%M:%S")
                with json_lock:
                    users = load_users()
                    if msg in users:
                        if users[msg].get("banned", False):
                            send(conn, "Vous êtes banni du serveur.")
                            break
                        users[msg]["last_seen"] = heure
                        role = users[msg].get("role", "user")
                        muted = users[msg].get("muted", False)
                    else:
                        users[msg] = {
                            "role": "user",
                            "banned": False,
                            "muted": False,
                            "last_seen": heure,
                        }
                        role = "user"
                        muted = False
                    save_users(users)

                with clients_lock:
                    if msg in clients:
                        send(conn, "Ce pseudo est déjà connecté.")
                        break
                    clients[msg] = {"conn": conn, "role": role,
                                    "muted": muted, "room": DEFAULT_ROOM}

                username = msg
                first_message = False
                send(conn, f"Bienvenue {username} ! Rôle : {role}. "
                           f"Salon : {DEFAULT_ROOM}. Tape /help.")
                broadcast(f"{username} a rejoint le chat.", conn, room=DEFAULT_ROOM)
            else:
                if msg.startswith("/"):
                    new_username = handle_commands(msg, conn, username)
                    if new_username:
                        username = new_username
                else:
                    with clients_lock:
                        is_muted = clients.get(username, {}).get("muted", False)
                    if is_muted:
                        send(conn, "Vous êtes muet, vous ne pouvez pas parler.")
                    else:
                        with clients_lock:
                            room = clients.get(username, {}).get("room", DEFAULT_ROOM)
                        broadcast(f"{username}: {msg}", conn, room=room)

    except (ConnectionResetError, OSError):
        print(f"[SERVER] ERROR : {addr} disconnected.")
    finally:
        left_room = None
        with clients_lock:
            if username in clients:
                left_room = clients[username].get("room")
                del clients[username]
        if left_room is not None:
            broadcast(f"{username} a quitté le chat.", conn, room=left_room)
        conn.close()
        print(f"[SERVER] {addr} disconnected.")


def start():
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    print(f"[SERVER] Created server {ADDR}")
    server.bind(ADDR)
    server.listen()
    print(f"[SERVER] Listening for new users...")

    while True:
        (conn, addr) = server.accept()
        thread = threading.Thread(target=handle_client, args=(conn,addr), daemon=True)
        thread.start()
        print(f"[SERVER] Active connections : {threading.active_count()-1}")


try:
    start()
except KeyboardInterrupt:
    print("\n[SERVER] Arrêt du serveur.")