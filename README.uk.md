<div align="center">

# 📞 site-lead

**Знаходить місцеві бізнеси без сайту або з поганим сайтом і складає з них готову таблицю для холодних звернень.**

Для фрилансерів і веб-студій, які роблять сайти для малого бізнесу.

[![Tests](https://github.com/Cammp3r/site-lead/actions/workflows/tests.yml/badge.svg)](https://github.com/Cammp3r/site-lead/actions/workflows/tests.yml)
[![Release](https://img.shields.io/github/v/release/Cammp3r/site-lead)](https://github.com/Cammp3r/site-lead/releases)
[![Python](https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![OpenStreetMap](https://img.shields.io/badge/data-OpenStreetMap-7EBC6F?logo=openstreetmap&logoColor=white)](https://www.openstreetmap.org/)
[![Google Places](https://img.shields.io/badge/optional-Google%20Places%20API-4285F4?logo=googlemaps&logoColor=white)](https://developers.google.com/maps/documentation/places/web-service)

[English](README.md) · **Українська**

</div>

---

Вказуєш місто й нішу (стоматології, барбершопи, кав'ярні…). site-lead:

1. збирає бізнеси з **OpenStreetMap** (безкоштовно, без ключа) і, якщо є ключ, з **Google Places API**;
2. прибирає дублікати й відкидає мережеві бренди;
3. ділить бізнеси на **«з сайтом»** і **«без сайту»** (Instagram чи Facebook замість сайту теж вважається «без сайту»);
4. **перевіряє кожен сайт**: чи відкривається, чи є HTTPS, чи є мобільна версія, як швидко вантажиться, яка оцінка Google PageSpeed;
5. записує все в **Excel** або CSV: зверху ті, з ким найлегше почати розмову.

Працює для будь-якої країни: місто, код країни й мову задаєш у командному рядку.

> [!NOTE]
> site-lead тільки збирає й перевіряє публічні дані. Він нічого нікому не надсилає, і автоматичної розсилки в ньому немає навмисно.

> [!TIP]
> Інтерфейс скрипту, колонки таблиці й тексти проблем сайту англійською, бо проєкт розрахований на всіх. Назви бізнесів і результати Google можна отримувати українською: `--language uk`.

## 🚀 Швидкий старт

Потрібен Python 3.10 або новіший.

```bash
git clone https://github.com/Cammp3r/site-lead.git
cd site-lead
pip install -r requirements.txt
```

**Варіант А: одна команда, без конфігу.** Стоматології в Києві:

```bash
python site_lead.py --city Київ --country UA --language uk --osm-tag amenity=dentist --query стоматологія --limit 30
```

**Варіант Б: майстер налаштування.** Відповідаєш на кілька питань (міста, країна, мова, ніші), і він сам створює `config.json`:

```bash
python site_lead.py --init
python site_lead.py --limit 30      # пробний запуск: по 30 бізнесів у кожній ніші
python site_lead.py                 # повний запуск
```

Файл з'явиться в папці `output/`, наприклад `output/leads_20261218_1030.xlsx`.

<details>
<summary><b>Покроково для Windows, якщо ти ніколи не запускав Python</b></summary>

1. Встанови Python з https://www.python.org/downloads/. При встановленні постав галочку **Add Python to PATH**.
2. Відкрий папку з проєктом, у рядку адреси Провідника набери `cmd` і натисни Enter.
3. Виконай по черзі:
   ```
   pip install -r requirements.txt
   py site_lead.py --init
   py site_lead.py --limit 30
   ```
4. Відкрий файл із папки `output` в Excel.

</details>

## ⌨️ Параметри командного рядка

Параметри з командного рядка мають перевагу над конфігом. Повний список: `python site_lead.py --help`.

| Параметр | Що робить |
|---|---|
| `--init` | майстер налаштування, створює `config.json` |
| `--config ФАЙЛ` | файл налаштувань (за замовчуванням `config.json`, інакше `config.example.json`) |
| `--list-niches` | показати ніші з конфігу |
| `--city НАЗВА` | місто, як на карті (місцевою мовою або англійською); можна кілька: `--city "Київ, Львів"` |
| `--country КОД` | код країни ISO 3166-1 (`UA`, `PL`…). Рекомендовано: так точно знайдеться потрібне місто |
| `--language КОД` | мова назв бізнесів і результатів Google (`uk`, `en`…) |
| `--area НАЗВА` | район для пошуку в Google; можна кілька разів |
| `--no-areas` | ігнорувати райони з конфігу |
| `--niche ТЕКСТ` | лише ніші з конфігу, в назві яких є цей текст; можна кілька |
| `--osm-tag КЛЮЧ=ЗНАЧЕННЯ` | разова ніша: [тег OpenStreetMap](https://wiki.openstreetmap.org/wiki/Map_features), напр. `amenity=dentist` |
| `--query ТЕКСТ` | разова ніша: що шукати в Google, напр. `"стоматологія"` |
| `--niche-name НАЗВА` | назва разової ніші |
| `--include-chains` | не відкидати мережеві бренди |
| `--source osm\|google\|both` | звідки збирати (за замовчуванням `both`) |
| `--limit N` | лише перші N бізнесів у кожній ніші (для тесту) |
| `--max-google-requests N` | максимум платних запитів до Google за запуск (300) |
| `--google-pages 1-3` | сторінок Google на запит, по 20 результатів |
| `--no-check` | без перевірки сайтів (швидше) |
| `--slow-seconds S` | після скількох секунд сайт вважається повільним (3) |
| `--workers N` | скільки сайтів перевіряти паралельно (8) |
| `--out ПАПКА` | куди зберігати результат (`output`) |
| `--csv` | CSV замість Excel |
| `--csv-sep СИМВОЛ` | роздільник CSV; для українського Excel став `";"` |

Приклади:

```bash
# Кав'ярні й ресторани з готового списку ніш, Київ, тільки OSM
python site_lead.py --city Kyiv --country UA --niche cafe --niche restaurant --source osm

# Барбершопи у Львові та Одесі через Google, максимум 50 платних запитів
python site_lead.py --city "Львів, Одеса" --country UA --language uk --query барбершоп \
  --source google --max-google-requests 50
```

## 🛠️ Конфіг

Для регулярних запусків тримай налаштування в `config.json` (його створює `--init`, або скопіюй `config.example.json`):

```jsonc
{
  "cities": ["Київ"],                    // як на карті
  "country": "UA",                       // код країни ISO 3166-1
  "language": "uk",                      // мова назв і результатів Google
  "google_areas": { "Київ": ["Оболонський район", "..."] },
  "niches": [
    {
      "name": "Стоматології",            // повна назва ніші
      "short": "Стоматології",           // коротка, для аркуша Excel (до ~18 символів)
      "google_queries": ["стоматологія"],// що шукати в Google
      "osm_tags": ["amenity=dentist", "healthcare=dentist"]
    }
  ],
  "skip_chains": true,
  "google_max_pages": 3,
  "google_max_requests": 300,
  "slow_seconds": 3.0,
  "check_workers": 8
}
```

У `config.example.json` є 18 готових ніш (англійською). Назви ніш і пошукові запити можна писати будь-якою мовою. `config.json` додано в `.gitignore`, тож твої налаштування лишаються локально.

**`google_areas`**: Google віддає максимум 60 результатів на запит, тому кожен запит повторюється для кожного району. Бізнесів знаходиться набагато більше, але й платних запитів більше.

## 📊 Що в результаті

Аркуш **Summary** зі статистикою по нішах, далі по два аркуші на нішу: **«… · website»** (з сайтом) і **«… · no website»** (без сайту).

- **«з сайтом»**: зверху ті, в кого найбільше проблем. Колонка **«Website issues (for your message)»** описує проблеми людською мовою, наприклад «No HTTPS: browsers mark the site as "Not secure"; Slow loading: 6.2 s».
- **«без сайту»**: зверху ті, в кого є телефон; поруч соцмережі й посилання **«Find on Google Maps»**, корисне для бізнесів з OSM без телефону.

## 🔑 Ключ Google Places API (необов'язково)

Без ключа site-lead працює тільки з OpenStreetMap. Даних по Україні там менше, особливо телефонів.

1. У [Google Cloud Console](https://console.cloud.google.com/) створи проєкт і підключи платіжний акаунт (Google вимагає його навіть для безкоштовного ліміту).
2. Увімкни **Places API (New)**. Для оцінки швидкості можна ще **PageSpeed Insights API**.
3. Створи API-ключ і обмеж його цими API.
4. Постав денний ліміт запитів у розділі **Quotas**. Поля «телефон» і «сайт» тарифікуються дорожче, тож актуальні ціни перевір на сторінці Google.
5. Збережи ключ у змінній середовища (ніколи не комітай його):

   ```bash
   # Windows (після цього перевідкрий cmd)
   setx GOOGLE_MAPS_API_KEY "твій_ключ"
   setx PAGESPEED_API_KEY "твій_ключ"      # необов'язково

   # macOS / Linux
   export GOOGLE_MAPS_API_KEY="твій_ключ"
   ```

## ✉️ Як писати клієнтам

Пиши сам, 10–20 листів на день, кожен під конкретний бізнес:

> Добрий день! Мене звати [ім'я], я роблю сайти для бізнесів у [місто]. Подивився сайт вашої стоматології:
> він відкривається близько 6 секунд, а на телефоні браузер позначає його як «не захищений».
> Через це частина клієнтів іде до конкурентів ще до того, як побачить ваші послуги.
> Можу безкоштовно показати, що саме виправити і скільки це коштуватиме.
> Якщо вам це нецікаво, просто напишіть, і я більше не турбуватиму.

Дані з карт бувають застарілими. Перед листом відкрий картку бізнесу за посиланням у таблиці.

## ⚖️ Відповідальне використання

- **Без спаму.** Масові однакові повідомлення без згоди вважаються спамом, і акаунти за таке блокують.
- **OpenStreetMap**: дані за ліцензією [ODbL](https://www.openstreetmap.org/copyright). Якщо публікуєш їх, вказуй «© учасники OpenStreetMap». Не навантажуй безкоштовні сервери Overpass.
- **Google Places**: використання даних регулюють [умови Google Maps Platform](https://cloud.google.com/maps-platform/terms).
- **Персональні дані**: контакти ФОП можуть бути персональними даними. Використовуй їх лише для доречної ділової пропозиції й видаляй на прохання людини.

## ❓ FAQ

<details>
<summary><b>Наприкінці з'явилося «There were problems during collection»</b></summary>

Публічні сервери Overpass часто перевантажені. site-lead сам чекає й повторює запит, але якщо не вийшло, запусти ще раз пізніше або лише для проблемних ніш через `--niche`.
</details>

<details>
<summary><b>OSM знайшов 0 бізнесів</b></summary>

Напиши назву міста так, як вона є на [openstreetmap.org](https://www.openstreetmap.org/), і додай `--country`.
</details>

## 🤝 Як долучитися

Pull request'и вітаються! Для великих змін спершу відкрий [issue](https://github.com/Cammp3r/site-lead/issues).

Тести: `pip install -r requirements-dev.txt`, потім `python -m pytest`. Історія версій: [CHANGELOG.md](CHANGELOG.md).

## 📄 Ліцензія

[MIT](LICENSE). Якщо site-lead допоміг знайти клієнтів, постав ⭐.
