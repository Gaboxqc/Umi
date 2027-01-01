# Umi quick start guide

Umi is an AI companion who lives on your Windows desktop. You talk to her in English or Spanish, and she answers out loud.

## Before you install

Your PC needs:

- Windows 11
- An NVIDIA graphics card with 8 GB of memory or more. With 12 GB she gets a bigger brain and chats better. To check: Task Manager, Performance, GPU, Dedicated GPU memory
- A recent NVIDIA driver ([nvidia.com/drivers](https://www.nvidia.com/drivers))
- 16 GB of RAM and 30 GB free, on an SSD if you can
- A microphone, and headphones or speakers

## Install

1. Download `Umi_0.2.0_x64-setup.exe` from the [download page](https://github.com/Gaboxqc/Umi/releases) and open it. Windows may warn you, because the installer isn’t signed: click More info, then Run anyway.
2. Accept the terms and install. If you already have Umi, install this one over her: she keeps her memory of you.
3. Open Umi. A window checks your PC, then asks your name and which face she should have: Mao, an example character, or an emoji.
4. Leave it downloading: 12 to 15 GB, from 20 minutes to a few hours. The window shows how much is left. You can close it: open Umi again and it goes on from there.
5. Umi starts by herself at the end. She needs 1 to 4 minutes to wake up, every time you open her.

## Talk to her

Point at her and three buttons appear: mic, sleep and chat.

![Umi on the desktop, with labels: the bubble shows what she is saying, click her to open the chat, and the mic, sleep and chat buttons are at the bottom right](images/umi-buttons.png)

1. Click the mic button. The first time, Windows asks for the microphone: click Allow. Green means she can hear you.
2. Say hello in English or Spanish. She answers in the same language, about 2 seconds after you stop.
3. Want to interrupt her? Just start talking, and she stops and listens.
4. To stop her listening from any window, press Ctrl+Alt+M. Press it again to turn her mic back on. Other apps still hear you. To change the key, open the chat and click it at the bottom.
5. Prefer to type? Click her to open the chat window, and write in the box at the bottom. Click her again to close it.

She remembers what you tell her about yourself. To see it all, open the chat and click Memories. Forget deletes one. Drag her to move her, and turn the mouse wheel over her to zoom. A click with the wheel shows all of her again.

## Things to ask her

Say or type any of these. She can open any app in your Start menu. In Spanish, “vos” works too: abrí Steam, cerrá Brave, poné el volumen a 30.

| To | In English | In Spanish |
| --- | --- | --- |
| Open an app | Umi, open Steam | Umi, abre Steam |
| Go to an app | Switch to Brave | Cambia a Brave |
| Close an app | Close Brave | Cierra Brave |
| Clear the screen | Minimize everything | Minimiza todo |
| Close everything | Close all windows | Cierra todas las ventanas |
| Change the volume | Set the volume to 30 | Pon el volumen a 30 |
| Mute your mic | Mute my mic for 15 minutes | Silencia mi micrófono por 15 minutos |
| Set a timer | Remind me in 10 minutes to check the oven | Recuérdame en 10 minutos revisar el horno |
| Turn off the PC | Turn off my PC | Apaga la compu |

⚠️ Save your work before “close all windows”: she does it right away. She asks first before closing Steam or Epic Games Launcher, and before turning off the PC. After your yes, you have 30 seconds to say “Umi, cancel”.

## Sleep, games and closing her

- **Sleep:** say “Umi, go to sleep” or click the moon. She also falls asleep after 30 minutes without you. If her mic is on, say “Umi” to wake her. Typing to her also works.
- **Games:** when a game from Steam, Epic, Riot or Xbox starts, she pauses and frees your graphics card. She comes back within a minute or two after you close it.
- **Umi’s icon next to the clock:** right-click it to hide her, turn on Start with Windows, or Quit. If you don’t see it, click the small arrow there.
- **New versions:** Umi downloads them by herself. To install one, click “Update now” in the chat. She closes, updates and opens again.

## If something goes wrong

| What you see | What to do |
| --- | --- |
| The setup stopped | Click Try again. If it stops at the same place, click Open the log and report what it says |
| The chat says “starting…” | Wait up to 4 minutes. She is loading |
| The chat says “failed” | Choose Quit from her icon next to the clock, then open her again |
| She doesn’t hear you | Check that the mic button is green, and that Windows uses the right microphone (Settings, System, Sound) |
| She is slow or her voice breaks up | Close your browser and other apps. On an 8 GB card, she needs almost all of it |
| The chat says “muted until” | Click Unmute next to it |

Report a problem on [GitHub](https://github.com/Gaboxqc/Umi/issues), which is public. The logs in her `data` folder contain what you said to her, so look before you share them.

## Your privacy

After the setup, Umi runs only on your PC: nothing you say to her goes online. She only asks GitHub whether there is a new version of her.

To remove her: Windows Settings, Apps, Umi, Uninstall. It asks whether to delete her downloads (up to 17 GB) and her memory of you too.

The character in the pictures is Mao. This content uses sample data owned and copyrighted by Live2D Inc.
