# Enterprise LangGraph Agent Framework

Bu proje, asenkron ve yüksek ölçekli kurumsal yapay zeka ajanlarını (AI Agents) yönetmek için geliştirilmiş **LangGraph** tabanlı bir orkestrasyon çerçevesidir. Gelişmiş hafıza yönetimi, tamamen izole araçlar (Tools) ve kesintisiz asenkron HTTP API desteği ile donatılmıştır.

## 🏗 Mimari Özellikler

- **Polimorfik Ajan Yapısı:** Ajanlar ve kullandıkları araçlar (Tools) dinamik olarak JSON tabanlı konfigürasyonlardan yüklenir.
- **Asenkron Orkestratör:** Kullanıcıdan gelen `/trigger` istekleri, sistemi bloklamadan OS seviyesinde (Thread) arka planda işlenir ve izlenir (`/threads`).
- **Global Exception Handling:** Ajanlar (veya bağlandıkları API'ler) çalışma anında çökse bile sistem ayakta kalır, süreçler `failed` durumuna düşürülerek hatalar `errors` dizisine loglanır.
- **Güçlü İzolasyon:** Her ajan ve thread kendi persistent diskine (volume) sahiptir. Threadler arası okuma/yazma işlemleri kesin suretle engellenir (Path Traversal Protection).
- **Hard Runtime Interruption:** Ajan 5 dakikalık bir API veya uyku işlemine kilitlenmiş (blocking) olsa dahi, dışarıdan gelen bir `triggerUpdate` mesajı anında OS sürecini iptal eder (`process.terminate()`) ve ajanı derhal yeni mesaja yönlendirir.

## 🐳 Docker ile Kurulum & Çalıştırma

Proje, geliştirme ortamları için tamamen Dockerize edilmiştir. 
Uygulama kodu (`app/`) container içerisine doğrudan mount edildiği için (volume bind), dışarıda yaptığınız kod değişiklikleri içeriye anında yansır (Uvicorn Auto-Reload).

Sistemi ayağa kaldırmak için:
```bash
docker-compose up --build
```
*API http://localhost:8000 adresinden yayın yapmaya başlayacaktır.*

---

## 🧪 Test Stratejisi (Offline & Mega-Test)

Projedeki testler dış dünyadan tamamen izole (%100 Offline) olarak çalışır. Hatalı çalışan dış servisler veya API limitleri testleri bozmaz (Flaky Test yoktur).
Testleri çalıştırmak için container içindeyken (veya venv üzerinden):
```bash
pytest app/tests/ -v
```

### Test Senaryolarımız
- **Senaryo A (HTTP Endpoint Kontrolleri):** Ajanın tetiklenmesi, kabul edilmesi (202) ve thread listesinde gözükmesi (`test_http_endpoints.py`).
- **Senaryo B (Tool Entegrasyonu):** Ajanın bir aracı çağırması ve başarıyla (`ended`) akışı tamamlamasının simülasyonu.
- **Senaryo C (Hata Yakalama - Exception Catching):** Sahte bir `TimeoutError` ile ajan çökertilir. Sistemin `failed` statüsüne geçip hatayı JSON içine logladığı doğrulanır.
- **Senaryo D (Hard Runtime Interruption):** Ajan uzun sürecek bir koda veya uykuya sokulur, dışarıdan anlık `triggerUpdate` fırlatıldığında ajanın anında kırılıp ikinci mesaja cevap ürettiği izlenir (`test_hard_interrupt.py`).
- **Mega-Senaryo (All Tools Flow):** Sistemdeki mevcut tüm araçlar tek bir senaryo içerisinde sırasıyla kullanılarak genel sağlamlık sınanır (`test_all_tools_flow.py`).

---

## ⚡ Tetikleyiciler (Triggers)

Ajanların nasıl ve ne zaman çalışacağını belirleyen tetikleyici (trigger) mekanizmalarıdır. Her ajanın `config.json` dosyasında birden fazla tetikleyici aynı anda tanımlanabilir.

### 1. HTTP Listener
Ajanın dışarıdan bir HTTP POST isteği (webhook, API çağrısı vb.) ile tetiklenmesini sağlar.
```json
{
  "type": "HTTPListener",
  "enabled": true,
  "route": "/api/v1/agent/test/trigger"
}
```

### 2. Periodic Trigger (Cron)
Ajanın arka planda, belirtilen cron zamanlamasına göre peryodik olarak kendi kendini tetiklemesini sağlar. Peryodik olarak çalışırken ajana verilecek ilk görev (prompt) `payload` içerisinde belirtilir.
```json
{
  "type": "PeriodicTrigger",
  "enabled": true,
  "cron": "*/5 * * * *",
  "payload": "Peryodik kontrol görevini çalıştır."
}
```

---

## 🛠 Ajan Yetenekleri (Tools) ve Konfigürasyonları

Her ajan kendi `config.json` dosyasındaki ayarlar ile araçlara erişir. Sistemde mevcut olan tüm araçlar ve config örnekleri aşağıdadır:

### 1. Local Isolated Volume Tool
Ajanın kendine tahsis edilen güvenli (thread-isolated) klasörde dosya okuma/yazma/listeleme işlemlerini yapmasını sağlar. Üst klasörlere (`../`) çıkış yapamaz.
```json
{
  "name": "LocalIsolatedVolumeTool",
  "enabled": true,
  "config": {
    "persistent_dir": "persistent"
  }
}
```

### 2. Subprocess Python Sandbox Tool
Ajanın Python kodu yazıp bunu güvenli izolasyon dizininde çalıştırmasına (subprocess) olanak tanır.
```json
{
  "name": "SubprocessPythonSandboxTool",
  "enabled": true,
  "config": {
    "persistent_dir": "persistent",
    "timeout": 15
  }
}
```

### 3. DuckDuckGo Web Search Tool
DuckDuckGo altyapısı ile ücretsiz web taraması yapar ve sayfaların HTML'ini temizleyerek sadece metin (scrape) olarak ajana getirir.
```json
{
  "name": "DuckDuckGoWebSearchTool",
  "enabled": true,
  "config": {}
}
```

### 4. Requests REST API Tool
Ajanın dış dünyadaki endpoint'lere GET, POST, PUT, DELETE vb. HTTP istekleri atabilmesini sağlar. Header ve JSON body destekler.
```json
{
  "name": "RequestsRestAPITool",
  "enabled": true,
  "config": {
    "timeout": 15
  }
}
```

### 5. SQLAlchemy Database Tool
Ajanın yapılandırılmış veritabanlarına sadece okuma amaçlı (`SELECT`) SQL sorguları atabilmesini sağlar.
```json
{
  "name": "SQLAlchemyDatabaseTool",
  "enabled": true,
  "config": {
    "connection_string": "sqlite:///mock.db"
  }
}
```

### 6. Docker Socket Manager Tool
Kurumsal veya DevOps ajanlarının doğrudan `docker.sock` üzerinden containerları listelemesi ve loglarını okuması için tasarlanmıştır.
```json
{
  "name": "DockerSocketManagerTool",
  "enabled": true,
  "config": {
    "socket_url": "unix://var/run/docker.sock"
  }
}
```

### 7. Mock RAG Search Tool (Doküman Arama)
Şirket içi pdf, wiki veya kurallar dokümanlarında vektörel arama (semantic search) yaparak ajana RAG desteği sunar.
```json
{
  "name": "MockRAGSearchTool",
  "enabled": true,
  "config": {
    "endpoint": "http://localhost:8000/vector_search"
  }
}
```

### 8. OpenProject Tool
Proje ve süreç yönetimi için OpenProject yazılımına entegre olur, görev okuma veya görev açma işlevlerini üstlenir.
```json
{
  "name": "OpenProjectTool",
  "enabled": true,
  "config": {
    "url": "http://localhost:8080",
    "api_key_env_var": "OPENPROJECT_API_KEY"
  }
}
```

### 9. Jira Tool
Ajanın Jira sistemine bağlanarak issue okuması (get_issue), yeni task oluşturması (create_issue) veya yorum yapmasını (add_comment) sağlar.
```json
{
  "name": "JiraTool",
  "enabled": true,
  "config": {
    "server_url": "https://sirket.atlassian.net",
    "email": "user@sirket.com",
    "api_token_env_var": "JIRA_API_TOKEN"
  }
}
```

### 10. Git Tool
Ajanın kendi izole dizini içerisinde `git clone`, `status`, `pull`, `commit` gibi operasyonları işletmesini sağlar. Subprocess ile doğrudan sistem `git` komutunu kullanır.
```json
{
  "name": "GitTool",
  "enabled": true,
  "config": {
    "working_dir": "persistent/git_repo"
  }
}
```
