#!/usr/bin/env python3
import sys
import socket
import json
import time

BASE_PORT = 12000
BUFFER_SIZE = 65535


class BrachaProcess:
    def __init__(self, pid, n, filename, m_mal=0):
        self.pid = int(pid)
        self.n = int(n)
        self.filename = filename

        # f = (n-1)/3 as in the pseudocode
        self.f = (self.n - 1) // 3

        # last m_mal pids are malicious followers
        self.m_mal = int(m_mal)
        self.is_malicious = (self.pid >= self.n - self.m_mal)

        # State
        self.received_propose = False  # received any propose yet
        self.sent_echo_for = set()     # values for which we already echoed
        self.sent_vote_for = set()     # values for which we already voted
        self.delivered_for = set()     # delivered values (should be at most one)

        self.echo_senders = {}  # val -> set(sender)
        self.vote_senders = {}  # val -> set(sender)

        # UDP socket
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("localhost", BASE_PORT + self.pid))

    def log(self, msg):
        sys.stderr.write(f"[Process {self.pid}] {msg}\n")
        sys.stderr.flush()

    def broadcast(self, msg_type, val):
        payload = json.dumps({"type": msg_type, "val": val, "sender": self.pid}).encode("utf-8")
        for i in range(self.n):
            self.sock.sendto(payload, ("localhost", BASE_PORT + i))

    def send_to(self, target_pid, msg_type, val):
        payload = json.dumps({"type": msg_type, "val": val, "sender": self.pid}).encode("utf-8")
        self.sock.sendto(payload, ("localhost", BASE_PORT + int(target_pid)))

    def leader_start_from_file(self):
        """
        Step 1: Propose (leader sends [Propose, msg] to followers).
        Your test file can contain multiple BCAST lines; we mimic your original behavior.
        """
        try:
            with open(self.filename, "r") as f:
                lines = f.readlines()

            current_target = 0
            for line in lines[1:]:
                parts = line.strip().split()
                if len(parts) >= 3 and parts[0] == "BCAST":
                    val = int(parts[1])
                    count = int(parts[2])
                    for _ in range(count):
                        if current_target < self.n:
                            self.send_to(current_target, "PROPOSE", val)
                            current_target += 1
        except Exception as e:
            self.log(f"Error parsing file: {e}")

    def handle_propose(self, val):
        """
        Step 2 (Receive Propose):
        If msg not received before, send [Echo, msg] to all.
        Teacher's malicious variant: malicious followers send [Echo, "HACK"] instead.
        """
        if not self.received_propose:
            self.received_propose = True

            if self.is_malicious:
                echo_val = "HACK"
                self.log(f"MALICIOUS step2: received PROPOSE({val}) -> broadcasting ECHO({echo_val})")
            else:
                echo_val = val

            if echo_val not in self.sent_echo_for:
                self.broadcast("ECHO", echo_val)
                self.sent_echo_for.add(echo_val)

    def handle_echo(self, val, sender):
        """
        Step 3:
        Receive [Echo, val] from (n - f) distinct processes -> send [Vote, val] to all.
        """
        if val not in self.echo_senders:
            self.echo_senders[val] = set()
        self.echo_senders[val].add(sender)

        if len(self.echo_senders[val]) >= (self.n - self.f):
            if val not in self.sent_vote_for:
                self.broadcast("VOTE", val)
                self.sent_vote_for.add(val)

    def handle_vote(self, val, sender):
        """
        Step 4:
        Receive [Vote, val] from (f + 1) distinct processes -> send [Vote, val] to all.
        Step 5:
        Receive [Vote, val] from (n - f) distinct processes -> deliver val.
        """
        if val not in self.vote_senders:
            self.vote_senders[val] = set()
        self.vote_senders[val].add(sender)

        vote_count = len(self.vote_senders[val])

        # Step 4 amplification
        if vote_count >= (self.f + 1):
            if val not in self.sent_vote_for:
                self.broadcast("VOTE", val)
                self.sent_vote_for.add(val)

        # Step 5 deliver
        if vote_count >= (self.n - self.f):
            if val not in self.delivered_for:
                print(f"[Process {self.pid}] DELIVERED {val}")
                sys.stdout.flush()
                self.delivered_for.add(val)
                sys.exit(0)

    def run(self):
        if self.pid == 0:
            # small sleep so sockets bind first
            time.sleep(0.1)
            self.leader_start_from_file()

        self.log(f"{'MALICIOUS' if self.is_malicious else 'HONEST'} (m_mal={self.m_mal}, f={self.f}, n={self.n})")

        while True:
            try:
                data, _addr = self.sock.recvfrom(BUFFER_SIZE)
                msg = json.loads(data.decode("utf-8"))

                m_type = msg.get("type")
                val = msg.get("val")
                sender = msg.get("sender")

                if m_type == "PROPOSE":
                    self.handle_propose(val)

                elif m_type == "ECHO":
                    self.handle_echo(val, sender)

                elif m_type == "VOTE":
                    self.handle_vote(val, sender)

            except KeyboardInterrupt:
                break
            except Exception as e:
                self.log(f"Error: {e}")
                break


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(1)

    p_id = sys.argv[1]
    f_name = sys.argv[2]
    m_mal = int(sys.argv[3]) if len(sys.argv) >= 4 else 0

    try:
        with open(f_name, "r") as f:
            n_procs = int(f.readline().strip())
    except Exception:
        sys.exit(1)

    p = BrachaProcess(p_id, n_procs, f_name, m_mal)
    p.run()
