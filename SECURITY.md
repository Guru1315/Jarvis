# Security

JARVIS holds private things: your conversations, facts about you and the text of your documents. This page says what protects them, and where the protection ends.

## Report a problem

Please do not write about a security problem in a public issue. Use **Security > Report a vulnerability** on the GitHub page of this project. If you cannot find that button, open an issue that only says that you found something. Describe what you did and what happened. There is one maintainer, so an answer can take some days.

Only the newest version gets corrections.

## What JARVIS protects you from

| Who or what | Protection |
| --- | --- |
| **Somebody else in the network**, for example in a café | JARVIS only listens on `127.0.0.1`, which no other device can reach. It does not start with another setting unless there is a password |
| **Somebody who finds the address of your phone access** | They first have to be in your private Tailscale network, and then know the password |
| **Somebody who guesses passwords** | A password needs at least 15 characters. After five wrong ones, each further try has to wait, up to 15 minutes. That leaves about 100 tries a day |
| **Somebody who copies the database** | The password and the keys of your devices are only saved as hashes, which cannot be turned back. The conversations in it are readable, see below |
| **Another website in your browser** | It cannot read anything from JARVIS, change anything or approve a draft. Browsers say which page a request comes from, and JARVIS refuses all others |
| **A website that points its own name at your computer** ([DNS rebinding](https://en.wikipedia.org/wiki/DNS_rebinding)) | JARVIS only answers under the names it knows |
| **Text that contains code**, from the model or a document | The page inserts it as plain text. As a second lock, the browser only runs scripts from JARVIS itself |
| **Instructions hidden in a document** | They can lead to a wrong answer. They cannot make JARVIS act: only your own message leads to a draft, and only your button carries it out |
| **A command for your computer that you did not give** | Only your own message can be a command, never a document or the model. The list of commands is fixed, and none of them deletes, types, closes programs or runs something that a message names. Sleep, restart and shutdown need your button. All of it is off until you turn it on |
| **Somebody who finds the address of your Activepieces flow** | Each message has a signature that needs your secret |
| **Another account on the same computer** | Only your own account may open the `data` folder. If a version before 0.7 made the folder, run `scripts\install_windows.ps1` once |
| **A manipulated package** | `requirements.lock` holds the checksum of every package. A different file is refused. GitHub looks for known problems every week |

## What it does not protect you from

- **Somebody who uses your computer while you are signed in to Windows**, or a harmful program that runs there. They can read the same files as you. Lock the screen, and turn on device encryption in Windows, in case the laptop is stolen.
- **Somebody who knows the password.** JARVIS is made for one person and has no accounts with different rights. If you have turned on [control of your computer](README.md#control-your-computer), this person can also open programs, lock the computer and shut it down.
- **Wrong answers.** The model makes mistakes. Read a draft before you approve it.
- **What you search for.** "Search for ..." opens a website such as Google with these words in the address, at once and without a button.
- **What you approve.** An approved email, event or row passes through Activepieces and Google.
- **What you allow Activepieces to do with your Google account.** It first asks for more than JARVIS uses, such as reading and changing all emails. You can remove these permissions before you connect. The [README](README.md#set-it-up) explains how.

## Good to know

- **Secrets** belong into `.env`. Git ignores this file, and errors and logs never show what is in it.
- **The log** in `data/logs` says what happened, but leaves out what you wrote, said or searched for. It also notes wrong passwords and refused requests.
- **Updates:** `git pull`, and install the packages again. The [README](README.md#set-up) shows how.
- `http://127.0.0.1:8000/docs`, the page for programmers, is the only one that loads something from the internet: its scripts come from a public server. JARVIS allows them to contact JARVIS and nobody else. If you never open this page, nothing is loaded.
