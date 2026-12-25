# Meta App Review for Nore

Written for the default `META_LOGIN_MODE=unified` (Instagram API with Unified Login).
Meta changes its dashboard often. If a name below is not there, trust the dashboard.

## 1. Before anything else

1. A business portfolio at business.facebook.com that belongs to your company, with **business verification** finished. Meta asks for the company's documents.
2. Nore running on its https address with the values from `.env.example`.
3. `COMPANY_NAME`, `COMPANY_ID`, `COMPANY_EMAIL` and `COMPANY_ADDRESS` set, so that `/privacy`, `/terms` and `/data-deletion` show no square brackets.
4. An Instagram professional account (Business or Creator) for testing, and a second, ordinary Instagram account that plays the customer.

## 2. Dashboard checklist

Create the app at developers.facebook.com, owned by the business portfolio, with the use case **Manage messaging & content on Instagram**.

**Use cases > Customize > API setup with Unified login**

| Where | Value |
|---|---|
| Configure your app > Create new configuration > Edit permissions | keep `instagram_basic`, `instagram_manage_messages`, `instagram_content_publish` |
| the same list | remove `instagram_manage_comments`, `ads_management`, `ads_read` and the ad account |
| Redirect URL | `https://nore.ge/api/instagram/oauth/callback` |
| Configure webhooks > Callback URL | `https://nore.ge/api/instagram/webhook` |
| Configure webhooks > Verify token | the value of `META_WEBHOOK_VERIFY_TOKEN` |
| Configure webhooks > Fields | `messages` |

The `config_id` in the Login URL goes into `META_CONFIG_ID`.

**App settings > Basic**

| Field | Value |
|---|---|
| App ID, App secret | into `META_APP_ID` and `META_APP_SECRET` |
| App domains | `nore.ge` |
| Privacy policy URL | `https://nore.ge/privacy` |
| Terms of service URL | `https://nore.ge/terms` |
| Data deletion request URL | `https://nore.ge/api/instagram/oauth/data-deletion` |
| App icon | 1024 x 1024 |
| Category, business email | yours |

**Facebook Login for Business > Settings**

| Field | Value |
|---|---|
| Valid OAuth redirect URIs | `https://nore.ge/api/instagram/oauth/callback` |
| Deauthorize callback URL | `https://nore.ge/api/instagram/oauth/deauthorize` |

If somebody needs a page with instructions instead of the callback, it is `https://nore.ge/data-deletion`.

## 3. Pilot shops before the review

Until the review is approved only invited accounts can connect.

1. API setup with Unified login > Generate access tokens > **Add account**, and invite the shop's account as an **Instagram Tester**.
2. The shop opens instagram.com in a browser: Settings > Website permissions > Apps and websites > Tester Invites, and accepts.
3. In the Instagram app the shop turns on **Allow access to messages** (Settings > Messages and story replies > Message controls > Connected tools).
4. The shop signs up on Nore and presses Connect Instagram.

Meta lists Advanced Access as a condition for some webhooks. If a tester's messages do not arrive, check that first.

## 4. The reviewer's account

```bash
docker compose exec -e REVIEW_EMAIL -e REVIEW_PASSWORD dropos python create_review_account.py
```

Set `REVIEW_EMAIL` and `REVIEW_PASSWORD` in your shell first. Never commit them. The script makes a shop with five sample products. Running it again sets the password anew.

Set `GEMINI_KEY` on the server, otherwise the reviewer sees no suggested replies.

Text for **Provide verification details**:

> Nore is a web app for shops that sell on Instagram. The interface is in English.
> 1. Open https://nore.ge and press Sign in. Use the email and password given below.
> 2. A popup opens. Press Connect Instagram. On Meta's page log in with a professional Instagram account, choose the business portfolio and the account, and approve the permissions. You return to Nore, which shows the account's name and "connected" and brings in the recent chats and posts. Later this button is under the profile, Settings, Instagram.
> 3. Close the popup and open the Inbox. From a different Instagram account send a direct message to the connected account, for example "How much is the moon lamp?". It appears in the Inbox within a few seconds.
> 4. Open the conversation. After about ten seconds a suggested reply appears. Press Send, or write your own reply. It arrives in Instagram.
> 5. Open Products. On a product press Post, then Post now. Open Posts and press Instagram to see the published post.
> 6. Press the profile at the bottom left and open Settings. Settings, Instagram, Disconnect ends the connection. Settings, Account, Delete account deletes everything.

## 5. Permissions

Meta wants at least one successful API call for each permission before you send the request. Doing the path above once with a tester account covers all three.

### instagram_basic

**What we use it for.** After the owner approves, we read the id and username of the Instagram accounts they shared. From the account they connect we read the name, bio and website, and up to 200 recent posts: photos, caption, link and date.

**Why the product needs it.** The owner has to see which account is connected and choose one if there are several. The id tells us which shop a message belongs to and which account to post from. The posts already show what the shop sells, so Nore makes the product list from them, with the name and the price in the caption, and the owner does not type everything again. New and edited posts are read every 30 minutes, so the list stays right. From the bio and captions Nore also takes facts such as the delivery price, so replies to customers are correct.

**Click path.** Sign in > Connect Instagram > approve > the popup shows `@username · connected` and the number of posts > Next > the products found in the posts.

**Screencast**
1. Start on https://nore.ge, signed out. Press Sign in and log in.
2. Press Connect Instagram. Show the whole of Meta's page: login, business portfolio, account, permissions. Approve.
3. Back in Nore, point at the username. Caption: "Nore reads the username to show which account is connected."
4. Press Next. Show the products found in the posts, and set a price where one is missing. Caption: "The shop's own posts become its product list."

### instagram_manage_messages

**What we use it for.** We receive the direct messages customers send to the shop's account and send the shop's replies. A reply is written by the owner, or suggested by AI from the shop's own products and prices and sent by the owner with one press. The owner can also turn on automatic sending. By default the first automatic reply says that it is automated. When the shop connects, we read its recent chats once, up to 20 messages each, so the owner sees the whole conversation. From the shop's own answers Nore learns facts about the shop, such as working hours. A fact from chats is used after the owner confirms it or after two customers got the same answer. Phone and account numbers are removed before the AI reads them, and nothing about customers is kept as a fact. We read the customer's name, username and profile photo to show the owner who is writing. We reply only within 24 hours of the customer's last message and never write first.

**Why the product needs it.** Answering customers is the main purpose of the product. Without this permission there are no messages to show and nothing can be sent.

**Click path.** Inbox > open a conversation > Send on the suggested reply, or write and send.

**Screencast**
1. Log in to Nore and press Connect Instagram. Show Meta's permission page and approve, in one take.
2. Show the Inbox next to a phone with the customer's Instagram.
3. On the phone send "How much is the moon lamp?".
4. The message appears in Nore. Open it. Caption: "A real direct message, received through the webhook."
5. Wait for the suggested reply. Caption: "Suggested from the shop's own product list. The owner decides."
6. Press Send. Show the reply arriving on the phone.
7. Type a second reply by hand, send it and show it on the phone.

### instagram_content_publish

**What we use it for.** We publish a photo or a carousel with a caption to the shop's own account, when the owner presses Post now or at the time the owner picked.

**Why the product needs it.** The owner prepares the product, price and caption once. The same product then feeds the replies, so a customer who asks about the post gets the right price.

**Click path.** Products > Post on a product > Post now > Posts > Instagram.

**Screencast**
1. Log in to Nore and press Connect Instagram. Show Meta's permission page and approve, in one take.
2. Open Products. Press Post on "Moon lamp".
3. Show the photos, price and caption. Change one word of the caption, so it is clear that the owner decides.
4. Press Post now and wait for "Posted".
5. Open Posts, press Instagram and show the live post with the same photo and caption.

## 6. Recording

- English interface: the switch opens from the profile at the bottom left.
- One video for each permission, each starting with the login and Meta's permission page.
- Record at 1080p or more, with the pointer visible. Add captions to every step.
- Do not show passwords, tokens or the App Dashboard.

## 7. Sending

1. Switch the app to **Live**.
2. App Review > Requests > Edit. Ask for Advanced Access to the three permissions, with the texts and videos from part 5.
3. Do not ask for anything else. Meta refuses requests for permissions the app does not use.
