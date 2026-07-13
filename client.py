import socket
import threading
import time
import os
SERVER = "127.0.0.1"
PORT = 5000
ADDR = (SERVER,PORT)
FORMAT = 'utf-8'
DISCONNECT_MESSAGE = "/quit"

client = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
ping_sent_at = None

def receive(client):
    global ping_sent_at
    while True:
        try:
            data = client.recv(1024)
        except OSError:
            break
        if not data:
            print("[CLIENT] Connexion fermée par le serveur.")
            break
        message = data.decode(FORMAT)

        if message == "__PONG__":
            if ping_sent_at is not None:
                rtt = (time.time() - ping_sent_at) * 1000
                print(f"Ping : {rtt:.1f} ms")
                ping_sent_at = None
            continue
        if message == "__CLEAR__":
            os.system("cls" if os.name == "nt" else "clear")
            continue

        print(message)

client.connect(ADDR)

thread = threading.Thread(target=receive, args=(client,))
thread.start()
connected = True
first_message = True
while connected:
    if first_message:
        message = input("> Enter your name :")
        first_message = False
    else:
        message = input("> ")
    if not message:
        continue
    if message == "/ping":
        ping_sent_at = time.time()
    client.sendall(message.encode(FORMAT))
    if message == DISCONNECT_MESSAGE:
        break

print("[CLIENT] Client shut down")
client.close()