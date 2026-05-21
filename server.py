import http.server
import json
import sqlite3
import os
import urllib.parse
from datetime import datetime, date
import hashlib

HOST = "0.0.0.0"
PORT = 8080
DB_PATH = "data/klinik.db"
LOG_PATH = "data/log_aktivitas.txt"
BACKUP_PATH = "data/backup_antrian.json"


def tulis_log(pesan):
    waktu = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    baris = f"[{waktu}] {pesan}\n"
    with open(LOG_PATH, "a", encoding="utf-8") as f:
        f.write(baris)


def backup_antrian_ke_json():
    conn = buat_koneksi()
    cursor = conn.cursor()
    hari_ini = date.today().isoformat()
    cursor.execute("""
        SELECT a.nomor_antrian, a.kode_antrian, p.nama_lengkap,
               p.no_hp, a.poli, a.status, a.waktu_daftar,
               a.waktu_panggil, a.loket
        FROM antrian a
        JOIN pasien p ON a.pasien_id = p.id
        WHERE DATE(a.waktu_daftar) = ?
        ORDER BY a.nomor_antrian
    """, (hari_ini,))
    rows = cursor.fetchall()
    conn.close()
    data = []
    for row in rows:
        data.append({
            "nomor_antrian": row[0],
            "kode_antrian": row[1],
            "nama": row[2],
            "no_hp": row[3],
            "poli": row[4],
            "status": row[5],
            "waktu_daftar": row[6],
            "waktu_panggil": row[7],
            "loket": row[8]
        })
    with open(BACKUP_PATH, "w", encoding="utf-8") as f:
        json.dump({"tanggal": hari_ini, "data": data}, f, ensure_ascii=False, indent=2)
    tulis_log(f"Backup antrian: {len(data)} record")


def baca_log(n_baris=50):
    if not os.path.exists(LOG_PATH):
        return []
    with open(LOG_PATH, "r", encoding="utf-8") as f:
        semua = f.readlines()
    return semua[-n_baris:]


def buat_koneksi():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def inisialisasi_db():
    os.makedirs("data", exist_ok=True)
    conn = buat_koneksi()
    cursor = conn.cursor()

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS pasien (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nama_lengkap TEXT NOT NULL,
            no_identitas TEXT UNIQUE NOT NULL,
            tanggal_lahir TEXT,
            jenis_kelamin TEXT,
            no_hp TEXT,
            alamat TEXT,
            email TEXT,
            password_hash TEXT,
            tanggal_daftar TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS jadwal_dokter (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nama_dokter TEXT NOT NULL,
            spesialisasi TEXT NOT NULL,
            poli TEXT NOT NULL,
            hari TEXT NOT NULL,
            jam_mulai TEXT,
            jam_selesai TEXT,
            kuota INTEGER DEFAULT 20,
            aktif INTEGER DEFAULT 1
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS antrian (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            pasien_id INTEGER,
            nomor_antrian INTEGER NOT NULL,
            kode_antrian TEXT NOT NULL,
            poli TEXT NOT NULL,
            dokter_id INTEGER,
            jenis TEXT DEFAULT 'walk-in',
            status TEXT DEFAULT 'menunggu',
            prioritas INTEGER DEFAULT 0,
            loket INTEGER DEFAULT 0,
            waktu_daftar TEXT DEFAULT CURRENT_TIMESTAMP,
            waktu_panggil TEXT,
            waktu_selesai TEXT,
            catatan TEXT,
            FOREIGN KEY (pasien_id) REFERENCES pasien(id),
            FOREIGN KEY (dokter_id) REFERENCES jadwal_dokter(id)
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS loket (
            id INTEGER PRIMARY KEY,
            nama TEXT NOT NULL,
            status TEXT DEFAULT 'aktif',
            petugas TEXT,
            antrian_sekarang TEXT DEFAULT '-',
            waktu_panggil TEXT
        )
    """)

    cursor.execute("SELECT COUNT(*) FROM loket")
    if cursor.fetchone()[0] == 0:
        loket_default = [
            (1, "Loket 1", "aktif", "Petugas A"),
            (2, "Loket 2", "aktif", "Petugas B"),
            (3, "Loket 3", "nonaktif", ""),
        ]
        cursor.executemany("INSERT INTO loket (id, nama, status, petugas, antrian_sekarang) VALUES (?,?,?,?,'-')", loket_default)
    else:
        try:
            cursor.execute("ALTER TABLE loket ADD COLUMN waktu_panggil TEXT")
        except sqlite3.OperationalError:
            pass

    cursor.execute("SELECT COUNT(*) FROM jadwal_dokter")
    if cursor.fetchone()[0] == 0:
        jadwal = [
            ("dr. Tirta Mandira Hudhi", "Penyakit Dalam", "Poli Umum", "Senin,Selasa,Rabu,Kamis,Jumat", "08:00", "12:00", 30),
            ("dr. Gia Pratama", "Anak", "Poli Anak", "Senin,Rabu,Jumat", "09:00", "13:00", 25),
            ("dr. Budi Santoso, Sp.OG", "Kandungan", "Poli Kandungan", "Selasa,Kamis", "10:00", "14:00", 20),
            ("dr. Ferdiriva Hamzah, Sp.M", "Mata", "Poli Mata", "Senin,Rabu", "08:00", "11:00", 15),
            ("dr. Arfhan Anwar, Sp.JP", "Jantung", "Poli Jantung", "Selasa,Jumat", "09:00", "12:00", 20),
        ]
        for j in jadwal:
            cursor.execute("""
                INSERT INTO jadwal_dokter
                (nama_dokter, spesialisasi, poli, hari, jam_mulai, jam_selesai, kuota)
                VALUES (?,?,?,?,?,?,?)
            """, j)

    conn.commit()
    conn.close()
    tulis_log("Database diinisialisasi")


def hash_password(password):
    return hashlib.sha256(password.encode()).hexdigest()


def daftar_pasien(data):
    conn = buat_koneksi()
    cursor = conn.cursor()
    cursor.execute("SELECT id FROM pasien WHERE no_identitas=?", (data["no_identitas"],))
    if cursor.fetchone():
        conn.close()
        return False, "NIK sudah terdaftar", 0
    pwd_hash = hash_password(data.get("password", "klinik123"))
    waktu_sekarang = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cursor.execute("""
        INSERT INTO pasien (nama_lengkap, no_identitas, tanggal_lahir,
                            jenis_kelamin, no_hp, alamat, email, password_hash, tanggal_daftar)
        VALUES (?,?,?,?,?,?,?,?,?)
    """, (
        data["nama_lengkap"], data["no_identitas"],
        data.get("tanggal_lahir", ""),
        data.get("jenis_kelamin", ""),
        data.get("no_hp", ""),
        data.get("alamat", ""),
        data.get("email", ""),
        pwd_hash,
        waktu_sekarang
    ))
    conn.commit()
    new_id = cursor.lastrowid
    conn.close()
    tulis_log(f"Pasien baru: {data['nama_lengkap']} (NIK: {data['no_identitas']})")
    return True, "Pendaftaran berhasil", new_id


def login_pasien(no_identitas, password):
    conn = buat_koneksi()
    cursor = conn.cursor()
    pwd_hash = hash_password(password)
    cursor.execute("""
        SELECT id, nama_lengkap, no_hp FROM pasien
        WHERE no_identitas=? AND password_hash=?
    """, (no_identitas, pwd_hash))
    row = cursor.fetchone()
    conn.close()
    if row:
        return True, {"id": row[0], "nama": row[1], "no_hp": row[2]}
    return False, {}


def cari_pasien(keyword):
    conn = buat_koneksi()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT id, nama_lengkap, no_identitas, no_hp, jenis_kelamin
        FROM pasien
        WHERE nama_lengkap LIKE ? OR no_identitas LIKE ?
        LIMIT 20
    """, (f"%{keyword}%", f"%{keyword}%"))
    rows = cursor.fetchall()
    conn.close()
    hasil = []
    for row in rows:
        if keyword.lower() in row["nama_lengkap"].lower() or keyword in row["no_identitas"]:
            hasil.append(dict(row))
    return hasil


def get_pasien_by_id(pasien_id):
    conn = buat_koneksi()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM pasien WHERE id=?", (pasien_id,))
    row = cursor.fetchone()
    conn.close()
    return dict(row) if row else None


def generate_kode_antrian(poli):
    kode_poli = {
        "Poli Umum": "A",
        "Poli Anak": "B",
        "Poli Kandungan": "C",
        "Poli Mata": "D",
        "Poli Jantung": "E",
    }
    prefix = kode_poli.get(poli, "Z")
    conn = buat_koneksi()
    cursor = conn.cursor()
    hari_ini = date.today().isoformat()
    cursor.execute("""
        SELECT COUNT(*) FROM antrian
        WHERE poli=? AND DATE(waktu_daftar)=?
    """, (poli, hari_ini))
    urutan = cursor.fetchone()[0] + 1
    conn.close()
    return f"{prefix}{urutan:03d}", urutan


def daftar_antrian(pasien_id, poli, dokter_id=None, jenis="walk-in", catatan=""):
    conn = buat_koneksi()
    cursor = conn.cursor()
    hari_ini = date.today().isoformat()
    cursor.execute("""
        SELECT COUNT(*) FROM antrian
        WHERE poli=? AND DATE(waktu_daftar)=? AND status != 'batal'
    """, (poli, hari_ini))
    jumlah = cursor.fetchone()[0]
    if jumlah >= 100:
        conn.close()
        return False, "", 0, "Kuota antrian penuh"
    kode, nomor = generate_kode_antrian(poli)
    prioritas = 1 if jenis == "reservasi" else 0
    waktu_sekarang = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cursor.execute("""
        INSERT INTO antrian (pasien_id, nomor_antrian, kode_antrian,
                             poli, dokter_id, jenis, prioritas, catatan, waktu_daftar)
        VALUES (?,?,?,?,?,?,?,?,?)
    """, (pasien_id, nomor, kode, poli, dokter_id, jenis, prioritas, catatan, waktu_sekarang))
    conn.commit()
    conn.close()
    tulis_log(f"Antrian baru: {kode} - Poli: {poli} - Jenis: {jenis}")
    backup_antrian_ke_json()
    return True, kode, nomor, "Antrian berhasil dibuat"


def get_antrian_hari_ini(poli=None, status=None, pasien_id=None):
    conn = buat_koneksi()
    cursor = conn.cursor()
    hari_ini = date.today().isoformat()
    query = """
        SELECT a.id, a.pasien_id, a.nomor_antrian, a.kode_antrian, p.nama_lengkap,
               p.no_hp, a.poli, a.status, a.jenis, a.prioritas,
               a.waktu_daftar, a.waktu_panggil, a.loket, a.catatan,
               COALESCE(d.nama_dokter, 'Umum') as nama_dokter
        FROM antrian a
        JOIN pasien p ON a.pasien_id = p.id
        LEFT JOIN jadwal_dokter d ON a.dokter_id = d.id
        WHERE DATE(a.waktu_daftar) = ?
    """
    params = [hari_ini]
    if poli:
        query += " AND a.poli = ?"
        params.append(poli)
    if status:
        query += " AND a.status = ?"
        params.append(status)
    if pasien_id:
        query += " AND a.pasien_id = ?"
        params.append(pasien_id)
    cursor.execute(query, params)
    rows = cursor.fetchall()
    conn.close()
    data = [dict(row) for row in rows]
    n = len(data)
    for i in range(n):
        for j in range(0, n - i - 1):
            a = data[j]
            b = data[j + 1]
            swap = False
            if a["prioritas"] < b["prioritas"]:
                swap = True
            elif a["prioritas"] == b["prioritas"] and a["nomor_antrian"] > b["nomor_antrian"]:
                swap = True
            if swap:
                data[j], data[j + 1] = data[j + 1], data[j]
    return data


def panggil_antrian(antrian_id, loket_id):
    conn = buat_koneksi()
    cursor = conn.cursor()
    waktu = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cursor.execute("""
        UPDATE antrian SET status='dipanggil', loket=?, waktu_panggil=?
        WHERE id=?
    """, (loket_id, waktu, antrian_id))
    cursor.execute("""
        SELECT a.kode_antrian, p.nama_lengkap, a.poli
        FROM antrian a JOIN pasien p ON a.pasien_id=p.id
        WHERE a.id=?
    """, (antrian_id,))
    row = cursor.fetchone()
    if row:
        cursor.execute("""
            UPDATE loket SET antrian_sekarang=?, waktu_panggil=?
            WHERE id=?
        """, (row["kode_antrian"], waktu, loket_id))
    conn.commit()
    conn.close()
    if row:
        tulis_log(f"Panggil: {row['kode_antrian']} ke Loket {loket_id}")
        backup_antrian_ke_json()
        return True, row["kode_antrian"], row["nama_lengkap"]
    return False, "", ""


def selesai_antrian(antrian_id):
    conn = buat_koneksi()
    cursor = conn.cursor()
    waktu = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cursor.execute("UPDATE antrian SET status='selesai', waktu_selesai=? WHERE id=?", (waktu, antrian_id))
    cursor.execute("SELECT loket FROM antrian WHERE id=?", (antrian_id,))
    row = cursor.fetchone()
    if row and row["loket"]:
        cursor.execute("UPDATE loket SET antrian_sekarang='-' WHERE id=?", (row["loket"],))
    conn.commit()
    conn.close()
    tulis_log(f"Antrian selesai: ID {antrian_id}")
    backup_antrian_ke_json()


def batal_antrian(antrian_id):
    conn = buat_koneksi()
    cursor = conn.cursor()
    cursor.execute("UPDATE antrian SET status='batal' WHERE id=?", (antrian_id,))
    conn.commit()
    conn.close()
    tulis_log(f"Antrian dibatalkan: ID {antrian_id}")


def get_statistik():
    conn = buat_koneksi()
    cursor = conn.cursor()
    hari_ini = date.today().isoformat()
    stats = {}
    for status in ["menunggu", "dipanggil", "selesai", "batal"]:
        cursor.execute("SELECT COUNT(*) FROM antrian WHERE DATE(waktu_daftar)=? AND status=?", (hari_ini, status))
        stats[status] = cursor.fetchone()[0]
    cursor.execute("""
        SELECT poli, COUNT(*) as total FROM antrian
        WHERE DATE(waktu_daftar)=? AND status != 'batal'
        GROUP BY poli
    """, (hari_ini,))
    stats["per_poli"] = {row["poli"]: row["total"] for row in cursor.fetchall()}
    conn.close()
    return stats


def get_display_loket():
    conn = buat_koneksi()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM loket ORDER BY id")
    rows = cursor.fetchall()
    conn.close()
    return [dict(row) for row in rows]


def get_jadwal_dokter():
    conn = buat_koneksi()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM jadwal_dokter WHERE aktif=1 ORDER BY poli")
    rows = cursor.fetchall()
    conn.close()
    return [dict(row) for row in rows]


class KlinikHandler(http.server.BaseHTTPRequestHandler):

    def log_message(self, format, *args):
        pass

    def kirim_json(self, data, kode=200):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(kode)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", len(body))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def kirim_html(self, isi, kode=200):
        body = isi.encode("utf-8")
        self.send_response(kode)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", len(body))
        self.end_headers()
        self.wfile.write(body)

    def baca_body_json(self):
        panjang = int(self.headers.get("Content-Length", 0))
        if panjang == 0:
            return {}
        raw = self.rfile.read(panjang)
        return json.loads(raw.decode("utf-8"))

    def baca_file_html(self, nama_file):
        path = os.path.join("templates", nama_file)
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                return f.read()
        return "<h1>404 - Halaman tidak ditemukan</h1>"

    def do_OPTIONS(self):
        self.send_response(200)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        params = urllib.parse.parse_qs(parsed.query)

        if path == "/" or path == "/pasien":
            self.kirim_html(self.baca_file_html("pasien.html"))
        elif path == "/anjungan":
            self.kirim_html(self.baca_file_html("anjungan.html"))
        elif path == "/loket":
            self.kirim_html(self.baca_file_html("loket.html"))
        elif path == "/display":
            self.kirim_html(self.baca_file_html("display.html"))
        elif path == "/api/antrian":
            poli = params.get("poli", [None])[0]
            status = params.get("status", [None])[0]
            pasien_id = params.get("pasien_id", [None])[0]
            data = get_antrian_hari_ini(poli, status, pasien_id)
            self.kirim_json({"sukses": True, "data": data})
        elif path == "/api/statistik":
            self.kirim_json({"sukses": True, "data": get_statistik()})
        elif path == "/api/loket":
            self.kirim_json({"sukses": True, "data": get_display_loket()})
        elif path == "/api/jadwal":
            self.kirim_json({"sukses": True, "data": get_jadwal_dokter()})
        elif path == "/api/pasien/cari":
            keyword = params.get("q", [""])[0]
            hasil = cari_pasien(keyword)
            self.kirim_json({"sukses": True, "data": hasil})
        elif path == "/api/log":
            baris = baca_log(100)
            self.kirim_json({"sukses": True, "data": baris})
        elif path.startswith("/static/"):
            file_path = path.lstrip("/")
            if os.path.exists(file_path):
                with open(file_path, "rb") as f:
                    isi = f.read()
                ext = os.path.splitext(file_path)[1]
                tipe = {".css": "text/css", ".js": "application/javascript", ".png": "image/png"}.get(ext, "text/plain")
                self.send_response(200)
                self.send_header("Content-Type", tipe)
                self.send_header("Content-Length", len(isi))
                self.end_headers()
                self.wfile.write(isi)
            else:
                self.kirim_json({"error": "File tidak ditemukan"}, 404)
        else:
            self.kirim_json({"error": "Endpoint tidak ditemukan"}, 404)

    def do_POST(self):
        path = self.path.split("?")[0]
        body = self.baca_body_json()

        if path == "/api/pasien/daftar":
            for field in ["nama_lengkap", "no_identitas"]:
                if field not in body:
                    self.kirim_json({"sukses": False, "pesan": f"Field {field} wajib diisi"}, 400)
                    return
            sukses, pesan, pid = daftar_pasien(body)
            self.kirim_json({"sukses": sukses, "pesan": pesan, "id": pid})

        elif path == "/api/pasien/login":
            sukses, data = login_pasien(body.get("no_identitas", ""), body.get("password", ""))
            self.kirim_json({"sukses": sukses, "data": data})

        elif path == "/api/antrian/daftar":
            pasien_id = body.get("pasien_id")
            poli = body.get("poli")
            if not pasien_id or not poli:
                self.kirim_json({"sukses": False, "pesan": "pasien_id dan poli wajib diisi"}, 400)
                return
            sukses, kode, nomor, pesan = daftar_antrian(
                pasien_id=pasien_id,
                poli=poli,
                dokter_id=body.get("dokter_id"),
                jenis=body.get("jenis", "walk-in"),
                catatan=body.get("catatan", "")
            )
            self.kirim_json({"sukses": sukses, "kode_antrian": kode, "nomor": nomor, "pesan": pesan})

        elif path == "/api/antrian/panggil":
            antrian_id = body.get("antrian_id")
            loket_id = body.get("loket_id")
            if not antrian_id or not loket_id:
                self.kirim_json({"sukses": False, "pesan": "antrian_id dan loket_id diperlukan"}, 400)
                return
            sukses, kode, nama = panggil_antrian(antrian_id, loket_id)
            self.kirim_json({"sukses": sukses, "kode_antrian": kode, "nama_pasien": nama})

        elif path == "/api/antrian/selesai":
            antrian_id = body.get("antrian_id")
            if not antrian_id:
                self.kirim_json({"sukses": False, "pesan": "antrian_id diperlukan"}, 400)
                return
            selesai_antrian(antrian_id)
            self.kirim_json({"sukses": True, "pesan": "Antrian selesai"})

        elif path == "/api/antrian/batal":
            antrian_id = body.get("antrian_id")
            if not antrian_id:
                self.kirim_json({"sukses": False, "pesan": "antrian_id diperlukan"}, 400)
                return
            batal_antrian(antrian_id)
            self.kirim_json({"sukses": True, "pesan": "Antrian dibatalkan"})

        elif path == "/api/backup":
            backup_antrian_ke_json()
            self.kirim_json({"sukses": True, "pesan": "Backup berhasil"})

        else:
            self.kirim_json({"error": "Endpoint tidak ditemukan"}, 404)


def jalankan_server():
    inisialisasi_db()
    tulis_log(f"Server dimulai di http://{HOST}:{PORT}")
    server = http.server.HTTPServer((HOST, PORT), KlinikHandler)
    print("=" * 50)
    print("  SISTEM ANTRIAN KLINIK")
    print("=" * 50)
    print(f"  http://localhost:{PORT}/pasien")
    print(f"  http://localhost:{PORT}/anjungan")
    print(f"  http://localhost:{PORT}/loket")
    print(f"  http://localhost:{PORT}/display")
    print("=" * 50)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        tulis_log("Server dihentikan")
        server.server_close()


if __name__ == "__main__":
    jalankan_server()
