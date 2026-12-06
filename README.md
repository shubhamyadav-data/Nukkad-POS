# Nukkad-POS

A Windows point-of-sale starter for small cafes. It includes a counter app, an owner sales dashboard, and an optional Telegram reporting bot.

**Nukkad-POS is the project name. Corner Cup Cafe is example branding only.** The cafe name is used in the default configuration, sample menu, receipt, logo, and screenshots to demonstrate the app; it is not a real or required business name. Replace it with your own business details and logo before using the POS for real sales.

A fresh install starts with a sample menu and no orders. The screenshots below use illustrative demo data. The app stores its database and business data locally on the computer running it.

**License:** [MIT](LICENSE) · **Platform:** Windows · **Python:** 3.11+

## Screenshots and features

The images below show sample data.

### Point-of-sale screen

![POS counter with sample menu items and a demo order](assets/screenshots/pos-screen.png)

Staff can choose menu items, set the order type, adjust quantities, review the tax and total, select Cash, UPI, or Card, and generate the bill.

### Owner dashboard

The dashboard turns saved orders into sales and payment reports.

#### Daily overview

![Dashboard with daily sales, bill count, GST, average bill, and top item](assets/screenshots/Owner%20Dashboard%201.png)

See today's bill count, sales, GST collected, average bill, and most-ordered item at a glance.

#### Products and order history

![Dashboard product sales and order history tables](assets/screenshots/Owner%20Dashboard%202.png)

Review product quantities and sales, then filter order history by a period such as today, yesterday, the last 7 days, the last 30 days, or all time.

#### Payment and all-time summaries

![Dashboard payment totals and all-time sales summary](assets/screenshots/Owner%20Dashboard%203.png)

Compare Cash, UPI, and Card collections and see all-time sales, order count, average bill, and GST totals.

### E-bill

![Example e-bill showing items, GST breakdown, total, and payment method](assets/screenshots/E-Bill%20Photo.png)

Each bill shows its invoice number, date, order type, items and quantities, taxable value, CGST and SGST, grand total, and payment method. Bills can be printed or saved as PDFs.

### Telegram sales bot

![Telegram bot help and sample sales report](assets/screenshots/Telegram.png)

Authorized Telegram users can request reports without opening the dashboard. Use `/today`, `/yesterday`, `/weekly`, `/lastweek`, and `/monthly` for sales periods; `/date DD/MM/YY`, `/month MM/YYYY`, `/range DD/MM/YY to DD/MM/YY`, and `/summary` for custom-period reports; and `/payments`, `/top`, `/orders`, and `/gst` for payment, product, order, and tax reports. The bot reports data only; it cannot create or change orders.

## Install and start the POS

You need a Windows computer and Python 3.11 or newer. The first install needs an internet connection to install Python packages.

1. Install Python from [python.org](https://www.python.org/downloads/) and enable **Add Python to PATH**.
2. Download this project and extract it to a permanent folder. Do not run it from inside a ZIP file.
3. Double-click `install.bat` and wait for **Installation complete**. This creates a virtual environment, installs dependencies, and creates or updates the local database (`pos.db`). On a new install, it adds the sample menu; it does not create any sales or orders.
4. Double-click `run_pos.bat`. The counter opens at <http://localhost:8502>. Keep its command window open while using the POS.
5. Before creating real bills, open **Business Settings** using the gear button. Enter your business name, address, and GSTIN if applicable, and upload your logo. Then open **Manage Menu** to replace the sample items and prices. Check the tax and printer settings.

The database is created automatically. Do not download or copy a `pos.db` from GitHub. Running the installer again does not erase existing orders.

## Owner dashboard

1. Double-click `run_dashboard.bat`. The dashboard opens at <http://localhost:8504>.
2. On first launch, open **Owner settings** in the sidebar and create a private password (at least 8 characters, with a letter and a number). Until a password is set, anyone who can access the dashboard can view its reports.
3. Click **Save settings**. The app stores the password and optional Telegram settings in a local `.env` file. On later visits, enter the password to unlock the dashboard.

The dashboard listens on this computer only by default. Do not expose it to the internet or a shared network.

## Optional Telegram reports

The bot sends sales reports; it cannot create or change orders.

1. Create a bot with Telegram's `@BotFather` and get your numeric Telegram user ID.
2. In dashboard **Owner settings**, enter the bot token and the allowed user ID, then save. Only listed IDs can use the bot.
3. Start `run_pos.bat` to start the bot automatically when configured, or run `run_bot.bat` to start it separately.
4. Open your bot in Telegram and send `/start`.

The default report time is 22:00 IST. Restart the bot after changing its token, allowed IDs, or report time. Leave the Telegram settings empty if you do not want to use the bot.

## Local data and privacy

- `pos.db` contains menu, settings, and order data.
- Bills and exports are saved under `monthly_sales`; uploaded logos are saved under `assets/logos`.
- Dashboard and Telegram settings are saved in `.env`.
- Back up these files privately. **Never publish your `.env`, database, real receipts, sales exports, backups, customer information, or real business logo.**
- `.gitignore` excludes these local files from normal Git staging. Review `git status` before publishing; ignore rules do not remove files that were already committed.

## License

Released under the [MIT License](LICENSE). Third-party packages and assets may have separate license terms.

## Troubleshooting

- If Windows cannot find Python, install Python and reopen the project folder.
- If an app asks you to run `install.bat`, run it once, then try again.
- If the Telegram bot does not start, check that the token and at least one allowed numeric user ID are set in **Owner settings**.
- Keep each app's command window open while you use it. Close that window to stop the app.

## From DEVELOPER to small shops Owner

This open-source POS is intended to give small shops a local option without a software subscription fee. Commercial POS services, including providers such as Petpooja,etc may have plans around ₹7,000–₹10,000 per year; pricing varies by plan and can change, so confirm current prices with the provider. Hardware, internet, setup, and maintenance may still involve costs.

Thanks for checking out Corner Cup Cafe POS and supporting open-source tools for small businesses!

Thanks 