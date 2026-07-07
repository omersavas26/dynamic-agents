# Enterprise LangGraph Agent Framework

Bu proje, asenkron ve yüksek ölçekli kurumsal yapay zeka ajanlarını (AI Agents) yönetmek için geliştirilmiş **LangGraph** tabanlı bir orkestrasyon çerçevesidir. Dosya tabanlı thread hafızası, tamamen izole araçlar (Tools) ve kesintisiz asenkron HTTP API desteği ile donatılmıştır.

## 🏗 Mimari Özellikler

- **Polimorfik Ajan Yapısı:** Ajanlar ve kullandıkları araçlar (Tools) dinamik olarak JSON tabanlı konfigürasyonlardan yüklenir. Config'de tanımlı ama sistemde kayıtlı olmayan bir tool adı, startup/trigger logunda uyarı üretir.
- **Asenkron Orkestratör:** Kullanıcıdan gelen `/trigger` istekleri, sistemi bloklamadan OS seviyesinde (Thread) arka planda işlenir ve izlenir (`/threads`).
- **Global Exception Handling:** Ajanlar (veya bağlandıkları API'ler) çalışma anında çökse bile sistem ayakta kalır, süreçler `failed` durumuna düşürülerek hatalar `errors` dizisine loglanır. Adım limiti aşımı ayrı bir `step_limit_reached` statüsü ile raporlanır.
- **Güçlü İzolasyon:** Her ajan ve thread kendi persistent diskine (volume) sahiptir. Threadler arası okuma/yazma işlemleri kesin suretle engellenir (Path Traversal Protection).
- **Atomik ve Eşzamanlılık-Güvenli İzleme:** `details.json` ve `state.json` yazımları atomiktir (temp dosya + `os.replace`) ve path bazlı kilitlerle serileştirilir. Eşzamanlı okuyucular hiçbir zaman yarım JSON görmez; bozuk bir dosya sessizce gizlenmez, API'de `corrupted` statüsü ile raporlanır.
- **Runtime Interruption (tool sınırlarında):** Çalışan bir thread'e `triggerUpdate` ile mesaj enjekte edilebilir. Mesaj bir sonraki agent adımında `[SYSTEM INTERRUPT]` olarak işlenir ve kalıcı state'e kaydedilir. Kesme garantileri tool bazında farklıdır (aşağıdaki tabloya bakınız).

### Runtime Interrupt Garantileri (Tool Bazında)

`triggerUpdate` mesajı geldiğinde:

| İşlem | Kesme Davranışı |
|---|---|
| `SubprocessPythonSandboxTool` | Süreç **anında terminate edilir** (`process.terminate()`) |
| `RequestsRestAPITool` | Sonuç beklemesi bırakılır; ancak gönderilmiş POST/PUT/DELETE isteği sunucuda **tamamlanmış olabilir** (sonuca uyarı yazılır) |
| LLM çağrısı, Web Search, SQL, Git, Jira, OpenProject | Çağrı **kesilmez**; interrupt bu çağrı bittikten sonra, bir sonraki agent adımında işlenir |

Yani "anında OS süreci iptali" yalnızca sandbox için geçerlidir; diğer işlemler için kesme, tool/adım sınırlarında gerçekleşir.

### Thread Statü Taksonomisi

`starting → running → ended | failed | step_limit_reached`

- **starting/running/resuming:** Aktif çalışma. Bu pencerelerde gelen `triggerUpdate` mesajları kuyruklanır, asla kaybolmaz veya 500 üretmez.
- **ended:** Başarıyla bitti; `state.json` diske yazıldı, thread `triggerUpdate` ile devam ettirilebilir.
- **failed / step_limit_reached:** Hata veya adım limiti; son bilinen state yine diske yazılır, thread devam ettirilebilir.
- **interrupted_by_server_restart:** Sunucu restart'ında yarıda kalan thread'ler (list ve detail endpointlerinde tutarlı şekilde) bu statüye çekilir ve statü diske de işlenir.
- **corrupted:** `details.json` parse edilemiyor (ör. disk hatası); listede gizlenmek yerine açıkça raporlanır.

### Hafıza Modeli ve Kalıcılık

Her thread `agents/<agent_id>/memory/<thread_id>/` altında yaşar:

- `details.json` — izleme: statü geçişleri, LLM/tool çağrıları, token sayacı, hatalar.
- `state.json` — LangChain mesaj geçmişi. **Her super-step sonunda** güncellenir; böylece süreç ortasında ölen (restart/crash) bir thread bile `triggerUpdate` ile son tamamlanan adımdan devam ettirilebilir.
- `memory.md` — append-only tam akış logu.
- `plan.md` / `summary_memory.md` — **opsiyonel** bağlam dosyaları: framework bunları otomatik üretmez; mevcutlarsa system prompt'a eklenir ve poller yeni thread açtığında (memory.md ile birlikte) kopyalanır.
- `workspace/` — tool'ların izole çalışma alanı.

## 🐳 Docker ile Kurulum & Çalıştırma

Proje, geliştirme ortamları için tamamen Dockerize edilmiştir.
Uygulama kodu (`app/`) container içerisine mount edilir (volume bind). Uvicorn auto-reload **varsayılan olarak kapalıdır**; geliştirme sırasında açmak için `app/global_config.json` içine `"http_server": {"reload": true}` ekleyin.

Sistemi ayağa kaldırmak için:
```bash
docker-compose up --build
```
*API http://localhost:8000 adresinden yayın yapmaya başlayacaktır.*

### Environment Variable Override'ları
`config.json` değerleri .NET Core stilinde `__` ayracı ile ezilebilir (hem HTTP hem scheduler/poller tetiklemelerinde aynı şekilde uygulanır):
```bash
llm__model_name=gpt-4o          # config["llm"]["model_name"]
triggers__0__enabled=false      # config["triggers"][0]["enabled"]
```
Not: Override'lar globaldir (tüm ajanlara uygulanır); ajan bazına özel override desteklenmez.

---

## 🧪 Test Stratejisi (Offline & Mega-Test)

Projedeki testler dış dünyadan tamamen izole (%100 Offline) olarak çalışır: web araması, REST, OpenProject, Jira, Docker ve git subprocess çağrıları mock'lanır. Hatalı çalışan dış servisler veya API limitleri testleri bozmaz (Flaky Test yoktur).
Testleri çalıştırmak için container içindeyken (veya venv üzerinden):
```bash
pytest app/tests/ -v
```

### Test Senaryolarımız
- **Senaryo A (HTTP Endpoint Kontrolleri):** Ajanın tetiklenmesi, kabul edilmesi (202) ve thread listesinde gözükmesi (`test_http_endpoints.py`).
- **Senaryo B (Tool Entegrasyonu):** Ajanın bir aracı çağırması ve başarıyla (`ended`) akışı tamamlamasının simülasyonu (`test_agent_orchestrator.py`).
- **Senaryo C (Hata Yakalama - Exception Catching):** Sahte bir `TimeoutError` ile ajan çökertilir. Sistemin `failed` statüsüne geçip hatayı JSON içine logladığı doğrulanır (`test_agent_orchestrator.py`).
- **Senaryo D (Runtime Interruption):** LLM çağrısı sırasında gelen `triggerUpdate` mesajının thread'i çökertmeden işlendiği ve `[SYSTEM INTERRUPT]` mesajının kalıcı state'e yazıldığı doğrulanır (`test_runtime_interrupt.py`).
- **Senaryo E (Resume & Statü Tutarlılığı):** Restart sonrası diskten devam etme, starting/resuming penceresinde mesaj kuyruklama, bilinmeyen thread'e 404, list/detail statü tutarlılığı ve scheduler lifespan smoke testi (`test_resume_and_status.py`).
- **Senaryo F (Eşzamanlılık):** Paralel yazar/okuyucular altında `details.json`'un her an geçerli JSON kaldığı stres testi (`test_memory_concurrency.py`).
- **Senaryo G (Poller):** Yeni görev/yorum tespiti, aynı cycle'da birden fazla WP'nin yorumlarının kaçmadığı, bağlam taşıyan retry ve `gave_up` davranışı (`test_triggers.py`).
- **Mega-Senaryo (All Tools Flow):** Sistemdeki 10 aracın tamamı tek akışta sırasıyla çağrılır ve her birinin **sonuç içeriği** doğrulanır (`test_all_tools_flow.py`).
- **Manuel Test:** Gerçek sunucu üzerinde sandbox interrupt akışı (`manual_hard_interrupt_test.py`, pytest kapsamı dışında).

---

## ⚡ Tetikleyiciler (Triggers)

Ajanların nasıl ve ne zaman çalışacağını belirleyen tetikleyici (trigger) mekanizmalarıdır. Her ajanın `config.json` dosyasında birden fazla tetikleyici aynı anda tanımlanabilir.

### 1. HTTP Listener
Ajanın dışarıdan bir HTTP POST isteği (webhook, API çağrısı vb.) ile tetiklenmesini sağlar. Endpoint her zaman `/api/v1/agent/{agent_id}/trigger` şablonundadır; `route` alanı yalnızca bilgilendirme amaçlıdır (routing'i değiştirmez).
```json
{
  "type": "HTTPListener",
  "enabled": true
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

### 3. OpenProject Poller
OpenProject üzerindeki work package'ları periyodik tarar; yeni görevlerde yeni thread açar, mevcut görevlere gelen kullanıcı yorumlarını çalışan thread'e enjekte eder (veya biten thread'i devam ettirir). Tüm HTTP çağrıları timeout'ludur ve worker thread'de çalışır — poller, API event loop'unu asla bloklamaz.
```json
{
  "type": "OpenProjectPoller",
  "enabled": true,
  "cron": "*/1 * * * *",
  "config": {
    "base_url": "https://openproject.example.com",
    "project": "proje-adi",
    "api_key_env_var": "OPENPROJECT_API_KEY",
    "assignee_id": 4,
    "max_retries": 3,
    "http_timeout": 10
  }
}
```
Davranış notları:
- Ajanın kendi (`[Agent: ...]` imzalı) yorumları yoksayılır (sonsuz döngü koruması).
- Aynı poll cycle'ında birden fazla WP güncellenmişse **hepsinin** yorumları işlenir; watermark (`last_checked`) cycle boyunca sabittir ve cycle sonunda görülen en yeni damgaya ilerletilir.
- `failed` biten thread'ler görev başlığı + son hata özetini içeren bir payload ile `max_retries` kadar yeniden denenir; limit aşımında mapping'e kalıcı `gave_up: true` işareti yazılır. `step_limit_reached` thread'leri retry edilmez (görev limitin altına inecek şekilde yeniden tasarlanmalıdır).

---

## 🛠 Ajan Yetenekleri (Tools) ve Konfigürasyonları

Her ajan kendi `config.json` dosyasındaki ayarlar ile araçlara erişir. Sistemde mevcut olan tüm araçlar ve config örnekleri aşağıdadır:

### 1. Local Isolated Volume Tool
Ajanın kendine tahsis edilen güvenli (thread-isolated) klasörde dosya okuma/yazma/listeleme işlemlerini yapmasını sağlar. Üst klasörlere (`../`) çıkış yapamaz.
```json
{
  "name": "LocalIsolatedVolumeTool",
  "enabled": true,
  "config": {}
}
```

### 2. Subprocess Python Sandbox Tool
Ajanın Python kodu yazıp bunu güvenli izolasyon dizininde çalıştırmasına (subprocess) olanak tanır.
```json
{
  "name": "SubprocessPythonSandboxTool",
  "enabled": true,
  "config": {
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
  "config": {}
}
```
