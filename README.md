# RansomwareIQ

Asisten tanya jawab soal pertahanan ransomware. Jawabannya diambil dari dokumen resmi CISA, NIST, dan MITRE ATT&CK, dan setiap poin jawaban menunjuk ke potongan dokumen yang bisa dibuka dan dicek sendiri.

Demo: **https://ransomware-iq.vercel.app**

Saya membuat ini untuk UKM yang tidak punya orang keamanan siber. Panduan resmi soal ransomware sebenarnya sudah ada dan gratis, tapi panjang, berbahasa Inggris, dan ditulis untuk pembaca teknis. Model bahasa umum bisa menjawab pertanyaan yang sama, tapi tanpa sumber dan kadang mengarang. Untuk topik keamanan, jawaban yang terdengar yakin tapi salah itu berbahaya. Jadi RansomwareIQ hanya menjawab dari dokumen, dan menolak kalau dokumennya tidak membahas.

Pertanyaan boleh dalam bahasa Indonesia atau Inggris. Jawaban mengikuti bahasa pertanyaan walaupun semua dokumennya berbahasa Inggris.

## Sumber dokumen

| Sumber | Versi |
| --- | --- |
| CISA #StopRansomware Guide | 3.0 |
| NIST IR 8374, Ransomware Risk Management: CSF 2.0 Community Profile | Rev. 1 final |
| NIST SP 800-61, Incident Response Recommendations | Rev. 3 final |
| MITRE ATT&CK Enterprise (STIX 2.1) | 20.1, 14 teknik yang umum dipakai ransomware beserta mitigasinya |

URL, tanggal terbit, tanggal unduh, dan hash SHA-256 setiap dokumen ada di `data/sources.json`. File aslinya tidak saya simpan di repo. Yang ada di repo hanya potongan teks yang dipakai untuk pencarian.

MITRE ATT&CK tidak saya ambil seluruhnya. Ribuan teknik yang tidak berhubungan dengan ransomware hanya akan menambah noise saat pencarian.

## Teknologi

- Python 3.12 dan FastAPI untuk backend
- Gemini API: `gemini-embedding-001` (768 dimensi) untuk embedding dan `gemini-3.5-flash-lite` untuk menyusun jawaban
- NumPy untuk menyimpan vektor dan menghitung cosine similarity
- TF-IDF yang saya tulis sendiri di atas NumPy untuk mode cadangan
- HTML, CSS, dan JavaScript biasa untuk frontend, tanpa framework
- Vercel Hobby untuk deploy

Tidak ada LangChain, vector database, atau model lokal. Corpus-nya hanya 198 potongan dan jarang berubah, jadi file `.npz` dan perkalian matriks sudah cukup. Lebih sedikit layanan berarti lebih sedikit yang bisa gagal, dan ukuran fungsi di Vercel tetap kecil.

## Cara kerja

**Offline, sekali saat dokumen berubah.** PDF diekstrak dengan `pypdf`. Header, footer, dan nomor halaman yang berulang dibuang, dan judul bagian dari bookmark PDF disimpan sebagai metadata. Teks dipotong jadi chunk maksimal 500 token dengan overlap 80. Untuk MITRE, satu teknik atau satu mitigasi jadi satu chunk. Setiap chunk lalu diubah jadi embedding dan disimpan di `data/index/`.

Ukuran 500/80 bukan tebakan. Saya bandingkan tiga ukuran (500/80, 650/90, 800/100) dan pilih yang MRR-nya paling tinggi.

**Saat ada pertanyaan:**

1. Pertanyaan diubah jadi embedding, lalu dibandingkan dengan semua chunk. Lima teratas diambil.
2. Kalau skor tertinggi di bawah 0.5333, pertanyaan dianggap di luar topik. Kalau di bawah 0.5898, buktinya dianggap tidak cukup. Di kedua kasus Gemini tidak dipanggil sama sekali, jadi tidak ada kuota yang terpakai dan tidak ada kesempatan untuk mengarang. Kedua ambang ini dihitung dari golden dataset.
3. Lima chunk diberi label `[c1]` sampai `[c5]` dan dikirim ke Gemini bersama pertanyaan. Gemini wajib membalas dalam JSON: ringkasan, daftar poin, ID sitasi untuk setiap poin, dan status.
4. Validator membuang ID sitasi yang tidak ada di hasil pencarian, juga poin yang tidak punya sitasi. Kalau setelah itu tidak ada sitasi yang tersisa, jawaban diubah jadi "bukti tidak cukup".
5. Frontend menampilkan jawaban, nomor sitasi yang bisa diklik, dan kartu sumber dengan kutipan dan link ke halaman dokumen aslinya.

**Kalau Gemini gagal.** Semua ini jalan di Gemini versi gratis, jadi kuota habis atau server penuh itu pasti terjadi. Kalau embedding gagal, pencarian pindah ke TF-IDF lokal dengan glosarium kecil Indonesia ke Inggris (cadangan ke backup, pemulihan ke recovery, dan seterusnya). Kalau embedding berhasil tapi generation gagal, hasil pencarian semantik tetap ditampilkan. Di kedua kasus aplikasi hanya menampilkan potongan sumber, tanpa jawaban AI, dan labelnya jelas bilang sedang mode cadangan. Lima pertanyaan contoh di halaman sudah punya jawaban tersimpan, jadi tetap bisa dicoba walaupun kuota habis.

## Hasil evaluasi

Golden dataset berisi 61 pertanyaan yang saya tulis manual dari membaca dokumen: 41 bisa dijawab (23 Inggris, 18 Indonesia), 10 buktinya tidak ada di dokumen, dan 10 di luar topik.

**Pencarian** (41 pertanyaan yang bisa dijawab)

| Metode | Recall@5 | MRR |
| --- | --- | --- |
| Embedding | 1.000 | 0.959 |
| TF-IDF dengan glosarium (mode cadangan) | 0.829 | 0.649 |

**Jawaban** (61 pertanyaan, Gemini sungguhan)

| Metrik | Hasil |
| --- | --- |
| Status sesuai harapan (jawab, bukti tidak cukup, atau di luar topik) | 60 dari 61 |
| Sitasi menunjuk ke potongan yang benar-benar ditemukan | 61 dari 61, tidak ada sitasi yang dibuang validator |
| Bahasa jawaban sama dengan bahasa pertanyaan | 41 dari 41 |
| Pertanyaan di luar topik tertahan ambang skor | 10 dari 10 |
| Pertanyaan tanpa bukti di dokumen yang ditolak | 10 dari 10 |
| Waktu jawab median | 3,2 detik (1,6 sampai 8,9 detik, 47 pertanyaan yang memanggil Gemini) |

Satu-satunya yang meleset adalah "Is CrowdStrike or SentinelOne the better EDR product for a small business?". Harapannya bukti tidak cukup, tapi model menolaknya sebagai di luar topik. Pertanyaannya tetap tidak dijawab.

Konfigurasi run ini: `gemini-3.5-flash-lite`, prompt v2, temperature 0.2, thinking minimal. Waktu jawab dihitung tanpa jeda percobaan ulang. Enam dari 47 pertanyaan sempat kena error 503 dari Gemini dan harus diulang.

Semua angka di atas diambil dari file di `data/evaluation/results/`: `retrieval_2026-12-04_223547.json` untuk pencarian dan `generation_full-v1_summary.json` untuk jawaban. Test di `tests/test_frontend.py` memastikan angka di halaman Evaluasi sama dengan isi file itu.

Yang belum saya ukur: apakah isi setiap kutipan benar-benar mendukung poin yang ditulis. Validator hanya memastikan sitasi menunjuk ke dokumen yang benar-benar ditemukan, bukan bahwa isinya cocok. Itu butuh review manual dan belum saya lakukan.

## Menjalankan di lokal

Butuh Python 3.12 dan API key Gemini dari Google AI Studio. Versi gratis sudah cukup.

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
copy .env.example .env
```

Isi `GEMINI_API_KEY` di `.env`, lalu:

```powershell
python scripts/dev_server.py
```

Buka http://127.0.0.1:8000. Tanpa API key aplikasi tetap jalan, tapi semua pertanyaan langsung masuk mode cadangan.

Index sudah ada di repo, jadi tidak perlu ingestion ulang. Kalau mau membangun ulang dari dokumen asli, unduh dokumennya ke `data/raw/` sesuai `data/sources.json`, lalu jalankan `scripts/ingest.py` dan `scripts/build_index.py`.

Test:

```powershell
pytest -q
```

Semua test jalan tanpa API key dan tanpa internet. Panggilan ke Gemini di test memakai mock. Test yang memanggil API sungguhan diberi marker `live` dan hanya jalan dengan `pytest -m live`.

## Struktur

```
api/index.py         entry point fungsi Vercel
app/ingestion/       parser PDF dan STIX, pembersihan, chunking
app/retrieval/       cosine similarity, TF-IDF, glosarium, metrik
app/generation/      klien Gemini, prompt, ambang, mode cadangan
app/citations/       validator sitasi
app/web.py           route FastAPI, validasi input, rate limit
public/              halaman Beranda, Chat, dan Evaluasi
scripts/             ingestion, build index, evaluasi
data/index/          chunks.json, vectors.npz, thresholds.json
data/demo/           pertanyaan contoh dan jawaban tersimpan
data/evaluation/     golden dataset dan hasil evaluasi
```

Rencana lengkap dan alasan setiap keputusan ada di [docs/PRD.md](docs/PRD.md).

## Batasan

- Hanya empat dokumen. Topik di luar itu, misalnya PCI DSS atau regulasi lokal, tidak akan dijawab.
- Golden dataset saya susun sendiri dan ukurannya kecil. Angka di atas belum tentu mewakili semua jenis pertanyaan.
- Mode cadangan memakai pencarian kata, bukan makna. Pertanyaan berbahasa Indonesia jadi lebih lemah di mode ini.
- Kuota Gemini gratis sekitar 500 pertanyaan per hari dan 15 per menit untuk semua pengunjung demo.
- Ini alat belajar dan referensi, bukan antivirus, pemindai, atau pengganti tim respons insiden.
- Pertanyaan dikirim ke Gemini API versi gratis, yang datanya bisa dipakai Google untuk mengembangkan produk. Jangan memasukkan data rahasia perusahaan.

## Atribusi

Proyek independen untuk portofolio. Tidak berafiliasi dengan CISA, NIST, maupun MITRE, dan saya tidak mengklaim memiliki dokumen mereka. Panduan CISA bertanda TLP:CLEAR, dan kedua publikasi NIST adalah karya pemerintah federal Amerika Serikat. Catatan lisensi per dokumen ada di `data/sources.json`.

© 2026 The MITRE Corporation. This work is reproduced and distributed with the permission of The MITRE Corporation. MITRE ATT&CK and ATT&CK are registered trademarks of The MITRE Corporation.

Font Instrument Serif dan Inter dipakai dengan SIL Open Font License.
