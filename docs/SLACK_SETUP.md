# Slack setup

About 10 minutes. You need a Slack workspace where you can install apps.

Slack sends button clicks to a public HTTPS URL, so the Tollgate handler must be reachable from the internet. Pick one:

- **Local, with a tunnel** (below). Good for development and recording the demo.
- **Deployed.** Run `tollgate slack-server --host 0.0.0.0` behind a TLS-terminating proxy. The handler needs a Temporal server it can reach (`TEMPORAL_ADDRESS`).

## 1. Start the handler and get a public URL

```
uv sync --extra slack
uv run tollgate dev --slack          # terminal 1: Temporal dev server + worker (needs the .env from step 4)
uv run tollgate slack-server         # terminal 2: handler on http://localhost:8080
cloudflared tunnel --url http://localhost:8080   # terminal 3: prints https://<random>.trycloudflare.com
```

`cloudflared` is a free single binary (https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/). `ngrok http 8080` works too. Your request URL is the printed address plus `/slack/interactions`.

## 2. Create the app from the manifest

1. Open https://api.slack.com/apps and click **Create New App**, then **From a manifest**.
2. Pick your workspace and click **Next**.
3. Choose **YAML**, paste the contents of `slack-app-manifest.yaml`, and change `request_url` to your URL from step 1. Click **Next**, then **Create**.

## 3. Install and collect values

1. On the app page, go to **Install App** (left menu) and click **Install to Workspace**, then **Allow**.
2. Copy the **Bot User OAuth Token** (starts with `xoxb-`).
3. Go to **Basic Information**, scroll to **App Credentials**, click **Show** by **Signing Secret**, and copy it.
4. In Slack, open the channel for approvals, click its name, and copy the **Channel ID** at the bottom of the About tab (starts with `C`).
5. Find each approver's **Member ID**: click their profile, then the three dots, then **Copy member ID** (starts with `U`).

## 4. Fill in `.env`

```
cp .env.example .env
```

Set `SLACK_BOT_TOKEN`, `SLACK_SIGNING_SECRET` and `SLACK_CHANNEL_ID`. `.env` is gitignored.

## 5. List approvers in `policy.yaml`

With Slack, `approvers` are Slack member IDs:

```yaml
rules:
  - match: send_refund
    rule: require_approval
    approvers: [U012ABCDEF]
```

## 6. Check it

Run `uv run tollgate demo --slack`. A message with **Approve** and **Deny** buttons should appear in the channel. If the buttons do nothing, open **Event Subscriptions / Interactivity** in the app settings and check that the request URL shows a green tick. A 401 in the handler log means the signing secret in `.env` does not match the app.
