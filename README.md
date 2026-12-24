<p align="center"><img src="app/static/icon.svg" width="80" height="80" alt="The kcal icon"></p>

<h1 align="center">kcal: a self-hosted calorie and macro tracker</h1>

<p align="center">A small calorie tracker for one person, made for the phone. It keeps a log of your food, calories, macros (protein, fat and carbs) and weight on your own server.</p>

<p align="center">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="docs/day-light.webp">
    <source media="(prefers-color-scheme: dark)" srcset="docs/clip-dark.webp">
    <img src="docs/clip-light.webp" width="300" alt="Logging a food: tap +, type yog, tap Greek yogurt, tap Add. The day goes from 814 to 996 kcal. Then History, with the weight chart.">
  </picture>
</p>

What you get:

- **Logging takes a few taps.** Pick a food you logged before, search about 7,400 common foods that come with kcal, scan a barcode, or copy yesterday's lunch.
- **You see where it is going.** Averages for each week against your goal, and a weight chart with a trend line.
- **Photos, if you want them.** Take a picture of a nutrition label or a meal, and Claude (an AI model made by Anthropic) fills in the numbers. This is off until you add an API key, and each photo costs a little. [A model on your own computer](#with-your-own-model) can do it instead.
- **It is small, and the data is yours.** One container that uses about 20 MB of memory, and one database file. No account, no ads, no tracking. kcal contacts only two other services: Open Food Facts, for a barcode it hasn't seen, and Anthropic, for photos, unless your own model reads them.

<p align="center">
  <picture><source media="(prefers-color-scheme: dark)" srcset="docs/day-dark.webp"><img src="docs/day-light.webp" width="24%" alt="A day: 875 of 1,900 kcal eaten, protein, fat and carbs, the weight, and five foods"></picture>
  <picture><source media="(prefers-color-scheme: dark)" srcset="docs/add-dark.webp"><img src="docs/add-light.webp" width="24%" alt="Adding a food: 180 g of Greek yogurt, picked from the foods logged before"></picture>
  <picture><source media="(prefers-color-scheme: dark)" srcset="docs/history-dark.webp"><img src="docs/history-light.webp" width="24%" alt="History: a weight chart with its trend and a goal, and the days of this week"></picture>
  <picture><source media="(prefers-color-scheme: dark)" srcset="docs/meal-dark.webp"><img src="docs/meal-light.webp" width="24%" alt="A meal photo's estimate: spaghetti bolognese, 703 kcal, with the parts Claude saw"></picture>
</p>

What it is not:

- It is not written by hand. AI wrote the code, and [a section below](#how-ai-was-used) says how.
- It is for one person. For a second person, [run a second container](#a-second-person).
- The page is in English only.
- There is no app in an app store. kcal is a web page that you can put on your home screen, and it needs a connection to your server.
- The camera can't scan barcodes on an iPhone yet, because Safari has its barcode reader switched off. Typing the number under the barcode works. On Android, use Chrome.

## Quick start

You need [Docker](https://docs.docker.com/engine/install/) with Compose.

1. Make a folder and download the compose file:

   ```bash
   mkdir kcal && cd kcal
   curl -fsSLO https://github.com/astijusar/kcal/releases/latest/download/docker-compose.yml
   ```

2. In the same folder, make a file named `.env` with this one line. Put your own password between the single quotes, with at least 12 characters:

   ```bash
   KCAL_PASSWORD='choose one'
   ```

   kcal doesn't start with this example, so do change it. If the password itself has a `'` in it, write it as `\'`.

3. Start it:

   ```bash
   docker compose up -d
   ```

4. Open `http://localhost:8091`, or `http://<address of the server>:8091` from another device, and sign in.

   On a rented server, that second address is normally refused, on purpose. Set up [HTTPS](#https) first. To try kcal before that, run `ssh -L 8091:localhost:8091 you@server` on your own computer and open `http://localhost:8091` there.

5. Log a first food: tap **+**, tap **Food** and type `banana`, tap **Bananas, raw** in the list, type `120` as the amount and tap **Add**. The day now shows 107 kcal. Tap **Set a goal** to say how much you want to eat in a day.

If the page doesn't open, `docker compose logs` says why.

**A tip for the search.** An everyday word such as `egg` or `milk` finds the plain food first. Add a word to get closer: `rice cooked`, `egg fried`. The names are American, so if a word finds nothing, try the American one. Once you have logged a food, it comes first.

### On your phone's home screen

- **Android:** open kcal in Chrome, open the ⋮ menu, and tap **Add to Home screen**. Do this with the https address (see below). With plain http you only get a shortcut that opens in a browser tab.
- **iPhone:** open kcal in Safari, tap **Share**, then **Add to Home Screen**.

You may have to sign in once more there. A sign-in lasts 90 days.

## HTTPS

`http://` is enough to try kcal at home. Set up `https://` before you use it every day, for two reasons:

- Browsers only let secure pages use the camera live, and the barcode scanner needs that. (Photos of labels and meals work without it.)
- With plain http, your password and your log cross the network readable to anyone on it.

kcal doesn't do HTTPS itself. Something in front of it does. Here are two ways. For both, first change the port line in `docker-compose.yml`, so that this is the only way in from other machines, and run `docker compose up -d` again:

```yaml
      - "127.0.0.1:8091:8091"
```

### With Tailscale

[Tailscale](https://tailscale.com) is a private network between your own devices. Nothing is open to the internet, and you need no domain. Install it on the server and on the phone, sign in to the same account on both, and keep it switched on when you use kcal. Then run this on the server (on Linux, maybe with `sudo`):

```bash
tailscale serve --bg 8091
```

The first time, it may give you a link to switch on HTTPS for your network. Then it prints your address, like `https://server.tail1234.ts.net`. It keeps working after a restart. To stop it: `tailscale serve --https=443 off`.

### With a reverse proxy and your own domain

A reverse proxy is a web server that takes the https requests and passes them on to kcal. Your domain must point to it.

[Caddy](https://caddyserver.com) gets the certificate by itself. For that, its ports 80 and 443 must be reachable from the internet. If you can't open them at home, use Tailscale instead. This is the whole `Caddyfile`:

```
kcal.example.com {
    reverse_proxy 127.0.0.1:8091
}
```

For nginx, with a certificate you already have:

```nginx
server {
    listen 443 ssl;
    server_name kcal.example.com;
    ssl_certificate     /path/to/fullchain.pem;
    ssl_certificate_key /path/to/privkey.pem;

    client_max_body_size 8m;       # photos
    location / {
        proxy_pass http://127.0.0.1:8091;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_read_timeout 180s;   # reading a photo can take a while
    }
}
```

Any other proxy works too, if it passes on the same three headers. `Host` is the name you opened. `X-Forwarded-Proto` tells kcal that you came over https, so your sign-in is never sent over http. `X-Forwarded-For` is the visitor's address, so that a stranger who guesses passwords doesn't slow down your own sign-in. Caddy and Tailscale send all three by themselves.

If the proxy runs in Docker, put both on one Docker network and use `kcal-kcal-1:8091` instead of `127.0.0.1:8091`. Make the network once with `docker network create proxy`, and add this to kcal's `docker-compose.yml` and to your proxy's:

```yaml
    networks: [proxy]        # inside the service, next to "ports:"

networks:                    # at the very end of the file
  proxy: { external: true }
```

## Settings

Put these in `.env`, one per line, with the value in single quotes. Then run `docker compose up -d`. [.env.example](.env.example) has the same list with more explanation.

| Setting | Default | What it does |
|---|---|---|
| `KCAL_PASSWORD` | none, you must choose | The password. `KCAL_PASSWORD=` with nothing after it means no login: everyone who can reach kcal can read and change your log, and use your Anthropic credit if you set a key. |
| `ANTHROPIC_API_KEY` | empty | A key that switches on [photo reading](#photos). Without it or your own model, the page has no photo button. |
| `LOCAL_VISION_URL` | empty | The address of [your own model](#with-your-own-model), such as `http://ollama:11434`. It then reads the photos instead of Claude, even if a key is set. A `docker-compose.yml` from version 1.0 [doesn't pass it on](#with-your-own-model). |
| `VISION_MODEL` | `claude-opus-5-6` | The Claude model that reads photos. `claude-haiku-5-5` is much cheaper. With `LOCAL_VISION_URL`, the name of your own model, which has no default. |
| `OFF_LANG` | `en` | The language of scanned products' names, where Open Food Facts has one. Two letters, such as `de`. |
| `ALLOW_HOSTS` | see [Staying safe](#staying-safe) | The names kcal answers to, with commas between them, such as `kcal.example.com`. |
| `ALLOW_NETS` | private networks and Tailscale | The network addresses kcal answers, with commas between them. |

To use another port, change the first `8091` in the `ports:` line of `docker-compose.yml`.

You will rarely need the rest. The compose file doesn't pass them on, so add them under `environment:` there:

| Setting | Default | What it does |
|---|---|---|
| `BIND`, `PORT` | `::` (every address), `8091` | Where kcal listens. Useful without Docker. |
| `DB_PATH` | `/data/kcal.db` | The database file. |
| `VISION_EFFORT` | `medium` | How much Claude thinks about a photo: `low`, `medium` or `high`. `none` is for older models without this setting, such as `claude-haiku-4-5`. With your own model the default is `none`: it answers without thinking first. |
| `VISION_URL` | empty | Your own service that reads photos instead of Claude. [app/server.py](app/server.py) describes the format. |
| `ANTHROPIC_BASE_URL` | `https://api.anthropic.com` | Another address for the Claude API, such as a gateway of yours. |
| `OFF_URL` | Open Food Facts | Another product database with the same format. `{code}` stands for the barcode. |

### A second person

Make a second folder with its own `docker-compose.yml` and `.env`. In its `docker-compose.yml`, change two things: the name in the line `name: kcal`, for example to `name: kcal-anna`, and the first `8091` in the `ports:` line, for example to `8092`. Without a new name, Docker replaces the first person's container.

Each person needs their own https address: a second name in your proxy, or a second port with Tailscale, such as `tailscale serve --bg --https=8443 8092`. If your proxy runs in Docker, the second container's name is `kcal-anna-kcal-1`.

## Photos

With an API key or [your own model](#with-your-own-model), a camera button appears next to the barcode button.

- **Nutrition label:** Claude reads the values per 100 g and the serving size. Check the numbers before you add them.
- **Meal:** Claude lists the parts it sees with their weights and adds up the calories, protein, fat and carbs. This is a rough estimate and can easily be 20 to 30% off. It gets better when you say what a photo can't show: "2 eggs fried in butter, I ate half". If the result looks wrong, tap **Tell Claude more** and it tries again with the same photo.

To switch it on with Claude:

1. Sign in at [platform.claude.com](https://platform.claude.com), add some credit and make an API key. A paid plan for the Claude app doesn't cover this.
2. Set a [monthly spend limit](https://platform.claude.com/spending/spend-limits) there, so that a mistake or a stolen key can't cost much.
3. Add this line to `.env` and run `docker compose up -d`:

   ```bash
   ANTHROPIC_API_KEY='sk-ant-...'
   ```

**What it costs.** These are estimates from the size of a request, not measured bills. With the default model, `claude-opus-5-6`, a label costs about 2 US cents and a meal about 3. With `claude-haiku-5-5`, either costs less than a tenth of a cent.

**Where photos go.** The photo, the food name and what you write about a meal go to Anthropic. kcal keeps no photos. Anthropic has [its own rules](https://privacy.claude.com/en/articles/7996866-how-long-do-you-store-my-organization-s-data) for how long it keeps data. The default model needs an account with 30-day data retention. A normal account has that. If yours has zero data retention, use `claude-haiku-5-5`.

### With your own model

An AI model on your own computer can read the photos instead. Then they don't go to Anthropic, and there is nothing to pay per photo. You need a program that runs the model, such as [Ollama](https://ollama.com), and a good graphics card. The model below, `qwen3.5:9b`, takes about 7.5 GB of the card's memory, so 8 GB is tight and 10 GB or more is better.

> [!IMPORTANT]
> **Test your model yourself before you rely on it.** Models differ a lot, and a wrong number looks just like a right one. Photograph about ten labels from your kitchen and compare every number with the packet. For meals, try a few that you weighed. kcal adds a note when a label's calories don't match its protein, fat and carbs, but that finds only some of the mistakes.

In a small test with 16 labels, `qwen3.5:9b` got every number right on 14 of them and `qwen3.5:4b` on 11. The smaller one once read 3.7 g of protein instead of 36. Claude Opus 5.5 got all 16 right. With 16 weighed meals, all three were about 30% off on average. This test is too small to promise anything for your photos.

To set it up with Ollama in Docker:

1. Next to `docker-compose.yml`, make a file named `docker-compose.override.yml` with this in it. Docker Compose adds it to the other file by itself.

   ```yaml
   services:
     kcal:
       environment:
         LOCAL_VISION_URL: "http://ollama:11434"
         VISION_MODEL: "qwen3.5:9b"

     ollama:
       image: ollama/ollama
       restart: unless-stopped
       depends_on: [kcal]  # so kcal runs even if the graphics card can't be used
       volumes:
         - ollama:/root/.ollama
       # No "ports:" here: Ollama has no password, and kcal reaches it without them.
       # NVIDIA; needs the NVIDIA Container Toolkit, and Compose 2.30 or newer:
       gpus: all
       # AMD: use the image ollama/ollama:rocm, and instead of the "gpus" line:
       # devices: [/dev/kfd, /dev/dri]

   volumes:
     ollama:
   ```

2. Start it and download the model:

   ```bash
   docker compose up -d
   docker compose exec ollama ollama pull qwen3.5:9b
   ```

3. Test it, as described above. To try another model, download it, change `VISION_MODEL` and run `docker compose up -d` again. The model must be able to see images.

Good to know:

- **Ollama on another computer:** use its address, such as `http://192.168.1.20:11434`, and leave out the `ollama` and `volumes` parts above. Ollama must [listen on the network](https://docs.ollama.com/faq), and then everyone in that network can use it. `localhost` doesn't work, because inside Docker it means the kcal container itself.
- **On a Mac,** Docker can't use the graphics chip. Install the Ollama app instead and use `http://host.docker.internal:11434`.
- **Speed:** on a 16 GB graphics card, a photo took about 4 seconds, and a few more when the model wasn't loaded yet. Without a graphics card it can take minutes, and kcal gives up after almost 3.
- **In `.env`:** the two settings can also go there, if your `docker-compose.yml` has a line for `LOCAL_VISION_URL`. The one from version 1.0 doesn't, so there the address does nothing, and with an API key photos still go to Anthropic. Use the file above, or add this line under `environment:`: `LOCAL_VISION_URL: "${LOCAL_VISION_URL:-}"`.
- **Where photos go:** to the address you set, and nowhere else. If you want them to stay at home, don't pick one of Ollama's `cloud` models, because those run on Ollama's servers.
- **Other programs:** llama.cpp and others have the same kind of API (OpenAI's chat completions with a JSON schema), but only Ollama is tested, with version 0.40.25. Use at least 0.31.2, because older ones could ignore the form of the answer that kcal asks for.

## Staying safe

**When you need a password.** Always set one if kcal can be reached from outside your home, if it is behind a reverse proxy, or if Docker runs on a rented server. Docker opens its ports past firewalls such as ufw, so "the firewall blocks it" may not be true. Without a password, kcal is only for a network where you trust everyone. As a second barrier, kcal without a password refuses visitors when the proxy reports that they come from the internet. Don't rely on that alone.

**Choosing it.** The password is the only lock, so make it long. Several random words are good. kcal warns in its log at the start when the password has fewer than 12 characters. After a few wrong passwords, the next try has to wait some seconds. That slows a guesser down but doesn't stop one: over 40,000 tries a day are still possible, which is enough to find a short password. While someone keeps guessing, new sign-ins can be blocked too, for as long as it goes on. Devices that are signed in don't notice.

**`ALLOW_HOSTS`** is the list of names you may open kcal with. IP addresses always work. Without a password, kcal by default answers only to names from a home network or Tailscale (`server`, `server.local`, `server.tail1234.ts.net`), so a domain of your own must be in this list. With a password, any name works. Setting it stops a bad web page from reaching kcal through your browser under another name. It doesn't stop a person who knows your address. If you set it, `localhost` works only if it is in the list too.

**`ALLOW_NETS`** is the list of addresses that may connect. It doesn't replace a password. A visitor who comes straight from the internet, without a proxy or Tailscale, is refused even if they know the password, and the page they get says so. That can also happen at home, if your devices use public IPv6 addresses. Behind a proxy, kcal sees only the proxy's address, and Docker can make a visitor from outside look like a private one. If you set it, keep `127.0.0.1` in the list, because the container's health check uses it.

**HTTPS.** Use it as soon as you sign in over a network you don't fully trust. See [above](#https).

**Signing out.** The **Sign out** button at the bottom of the Goal page is only for the browser you use.

**If you lose your phone,** sign in on another device, open **Goal**, and tap **Sign out everywhere**. This ends every sign-in, also the one on the lost phone. If the phone knew the password, change the password in `.env` and run `docker compose up -d`. That signs out every device too.

If you find a security problem, please see [SECURITY.md](SECURITY.md).

## Update, back up, restore

Run these in the folder with `docker-compose.yml`.

**Update:**

```bash
docker compose pull && docker compose up -d
```

This gets the newest 1.x version. Your `docker-compose.yml` and `.env` can stay as they are. The [release notes](https://github.com/astijusar/kcal/releases) say what is new, and whether a new setting needs a line in `docker-compose.yml`.

**Back up**, while kcal runs:

```bash
docker compose exec -T kcal python backup.py save > kcal-$(date +%F).db
```

It says how many entries it saved. Copy the file to another machine. Your password and keys are not in it, so keep a copy of `.env` too.

**Restore:**

```bash
docker compose exec -T kcal python backup.py restore < kcal-2026-12-31.db
```

This replaces the whole log. kcal first keeps a copy of the current one next to the database. To move to another server, start kcal there and restore the backup.

> [!WARNING]
> `docker compose down -v` deletes your log. Without `-v`, `docker compose down` only removes the container, and the log stays.

### Nightly builds

If you don't want to wait for a release: every night, the newest code on `main` becomes the image `nightly`, if it passes the tests. It has the latest features and fixes, and sometimes a new mistake.

Make a backup first. Then change the `image:` line in `docker-compose.yml` and update as above:

```yaml
    image: ghcr.io/astijusar/kcal:nightly
```

To go back, put `kcal:1` there again. The best time is right after a release. At other times, a nightly may already have changed the database in a way that the release can't read. Then restore the backup you made before you switched. What you logged since then is not in it.

## Everything it does

**Logging**

- An entry has a name, calories, protein, fat and carbs, and an amount if you like. You can log to any day, and edit or delete later. Deleting has an undo.
- Amounts are in g or ml, or in pieces, teaspoons, tablespoons, cups, slices or servings. With imperial units, also in ounces and fluid ounces (the American ones).
- Type the values for the whole portion, or per 100 g as on a label, or per piece. The page works out the total as you type. `12,5` and `12.5` both work.
- Every entry keeps its own numbers. Changing a food later never changes a past day.
- The search ignores capitals and accents: "creme" finds "Crème". A food you logged before comes back with its last values and scales to a new amount.
- Copy from another day: entries you added together show up as one group, so a usual lunch is one tap.
- **CSV export**, for a spreadsheet: on the Goal page, pick the first and the last day. The file has every entry from those days, oldest first, with its day, name, calories, protein, fat, carbs, amount and unit. `created_at` is when you added it, in UTC. It is not a backup: goals and weights are not in it, and kcal can't read it back. In the home-screen app on an iPhone, the export needs [HTTPS](#https).

**Barcodes**

- kcal asks [Open Food Facts](https://world.openfoodfacts.org) once for each new barcode and remembers the answer.
- If a product isn't there, type its values once, or take a photo of the label. kcal saves them for that barcode.
- If you correct a product, kcal keeps your version.
- For pieces, cups or servings, kcal remembers what one of them weighs.

**Goals and history**

- Set a daily goal for calories, and if you like for protein, fat and carbs. A new goal starts today. Past days keep the goal they had, and days before your first goal show that one.
- History shows each week with its average per day. It leaves out today and days with nothing logged.
- Pick metric (kg, g, ml) or imperial units (lb, oz, fl oz) on the Goal page, under your goal. The choice counts on all your devices, and you can switch at any time: weights are converted, and entries keep the unit you logged them in. Protein, fat and carbs are always in grams, as on labels.
- Log your weight once a day. The chart shows the last 90 days, a trend line (the average of 7 days, which smooths out daily ups and downs) and the change per week.
- With a goal weight, the chart shows about when you would reach it at the pace of the last 4 weeks.

## How AI was used

kcal is written by AI. The ideas and the decisions are mine. Claude, Anthropic's AI model, wrote the code, the tests and this documentation.

I checked its work mostly by using the app and looking at how it behaves, not by reading all of the code. I use kcal every day myself. Automatic tests check the server, the page and the Docker image after every change.

If you read the code and find something wrong, please [open an issue](https://github.com/astijusar/kcal/issues). For a security problem, see [SECURITY.md](SECURITY.md).

## How it is built

- `app/server.py` is the whole server: Python's standard library and SQLite, with no other packages. The API is described at the top of the file.
- `app/static/` is the page: plain HTML, CSS and JavaScript, with no build step.
- `app/vision.py` sends photos to Claude, and `app/local_vision.py` to a model of your own. `app/backup.py` saves and restores.

**Without Docker** you need Python 3.10 or newer:

```bash
git clone https://github.com/astijusar/kcal.git && cd kcal
KCAL_PASSWORD='choose one' DB_PATH=./data/kcal.db python3 app/server.py
```

**Tests:** `python3 -m unittest discover -s tests` runs the ones for the server. [CONTRIBUTING.md](CONTRIBUTING.md) has the rest.

## Data and licences

- kcal is under the [MIT licence](LICENSE).
- Scanned products come from [Open Food Facts](https://world.openfoodfacts.org), under the [Open Database License](https://opendatacommons.org/licenses/odbl/1-0/). © Open Food Facts contributors.
- The common foods come from the U.S. Department of Agriculture: [FoodData Central](https://fdc.nal.usda.gov), SR Legacy, 2018. This data is in the public domain.

kcal is not affiliated with Anthropic, Open Food Facts or the USDA.

kcal is a notebook, not medical advice. Its numbers can be wrong, so ask a doctor or dietitian about your health.
