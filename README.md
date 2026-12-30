# **WW-BCK-Animation-Editor**

<img width="1500" height="832" alt="Screenshot 2026-12-30 at 12 45 36 AM" src="https://github.com/user-attachments/assets/540f39fd-90b8-4576-b024-1c6299a7efd0" />


- This is a Blender add-on for the animations of The Legend of Zelda: The Wind Waker for the GameCube. You can open the animations of the game, change them, and make new ones.
- Every character in the game moves with .bck files. A .bck file says how all the bones of a model turn and move, for example when Link walks or an enemy attacks. The .bck files are inside the .arc files in files/res/Object, usually together with the model.
- The add-on opens the .arc file, shows the model with its real bones from the game, and lets the bones play the animation. You change it with normal keys, like any other animation in Blender. Then you save it with one button, and it makes the .bck and a finished copy of the .arc file.
- You don't have to rig anything. The bones and the skin come from the model of the game.
- For the live cutscenes there is [WW-STB-Cutscene-Editor](https://github.com/Divinakra140/WW-STB-Cutscene-Editor), and for the prerendered movies there is [Wind-Waker-MP4-THP-Converter](https://github.com/Divinakra140/Wind-Waker-MP4-THP-Converter).

## What you need

- You need Blender, which is free at [blender.org](https://www.blender.org/), and the files of your own copy of the game. There are no game files in here. The add-on was tested with Blender 2.79 and 4.5, and with the USA version of the game
- You need to know how to animate in Blender. This tool doesn't animate for you, it only brings the animations from the game into Blender and back.
- Extract the whole game first. In Dolphin, right-click the game, go to Properties, then Filesystem, right-click the disc and pick Extract Entire Disc. You can also use [GCFT](https://github.com/LagoLunatic/GCFT).

## How to install it

- Download WW-BCK-Animation-Editor.zip from the Releases page and unpack it. Inside is another zip called "Blender add-on.zip". Don't unpack that one.
- In new versions of Blender, go to Edit, Preferences, Add-ons, click the little arrow at the top right and pick Install from Disk. In Blender 2.79, go to File, User Preferences, Add-ons and pick Install Add-on from File.
- Pick "Blender add-on.zip" and switch the add-on on.
- In Blender 2.79, also press "Save User Settings" at the bottom of that window. Otherwise the add-on is switched off again the next time you start Blender.
- In the 3D view, press N and click the tab "WW Animation". In Blender 2.79, press T instead, the tab is on the left side.
- If you downloaded the source instead, run make_zip.py once. It makes the zip for Blender.

## How to change an animation

- Press "Open a model" and pick an .arc file from files/res/Object of your extracted game.
- You see the model, its bones, and a list with all the animations that fit it. The number next to the name is the last frame. Pick one and press "Open this animation".
- Select a bone, go to a frame, turn the bone with R and press I to make a key. "Make keys by itself" does the last part for you.
- "Make the end like the start" gives the last frame the same pose as the first one. That's for animations that play again and again, like walking.
- Press "Save for the game". A window asks you if you want a separate .arc file, if the one you opened gets replaced, or if you only want the .bck file.
- The first time, you also pick a folder for your animations when you press the button at the bottom. Only replacing the file without a backup doesn't need one. Pick a folder outside of your game, for example in Documents. You only have to do this once, and you can change it later under "Saved in" in the panel.
- Every .arc file gets its own folder in there, like "Link animations". If you work on two games that both have a Link.arc, each one gets its own.
- "Make a separate .arc file" leaves the file you opened alone. Your .bck and the finished .arc go into your animations folder, and the .arc is in the folder "new" there. Your game doesn't change until you copy that .arc into it yourself.
- "Replace the .arc file I opened" writes your animation right into that file, so there is no second one. It will never be the same again, and you can't undo it in Blender. If you switch off the backup, a second window asks you if you are sure. With the backup on, the folder you pick is only for the backup and your .bck files. The .arc file stays where it is. Leave "Keep a backup of the old file" on. The old file is then kept in your animations folder, in "backup". Your .bck goes there too.
- "Only make the .bck file" makes no .arc at all.
- You can change as many animations as you want. All the ones you saved go into the same new .arc file.
- To go on later, save your .blend file. "Start over" reads an animation from the file again.

## Files with more than one model

- Many .arc files have more than one model inside. The Darknut in Tn.arc, for example, has his body, armor, shield and helmets as separate models.
- The add-on opens the body and puts the other parts on it, in the same place where the game puts them. You see heads, hair, hats, hands, masks, tails, weapons and bags on the character, and they move together with it.
- Under "What it wears and holds" you can show or hide each part with one click. Some parts are hidden at first, because the character doesn't always have them, like a letter or a telescope.
- Some parts have animations of their own, like the armor of the Darknut or the bow of Zelda. Their bones are there too. You can change both at once, and when you save, all the animations go into the same .arc.
- For a few characters with a separate head, like the pirates or rito, the add-on puts the head on by itself.
- The Rito, Medli and Komali have their arms and wings in the same .arc as other models. The add-on puts them on the body, and they move together with it. You can change both at once, and when you save, both animations go into the same .arc. If an animation is made for wings, you see the wings and not the arms.
- The hair of most characters has bones in the body, so you find it there.
- Everything else in the file is in the list "Also in this file", for example pieces that break off, effects, or other characters. Click on one, and it appears next to the first one, with its own bones and its own animations. The list always shows the animations of the model you selected.
- The Demo files of the cutscenes have many animations for characters that are in other files, like Zelda in Zl.arc. If you open the Demo file inside of the extracted game, the add-on finds these characters in the same folder and puts them in the list "Also in this file" too. When you change one of their animations, it's saved in the Demo file, where it came from.

## How to make a new animation

- Press "New animation" and give it a name and a last frame. The game plays 30 frames in one second. It can start with the pose you see or with the resting pose of the model.
- To see it in the game, save it with the name of the animation you want to replace. The game doesn't know new names by itself.
- If you use a new name, you still get the .bck file. It only goes into the .arc file if that doesn't break the other animations. Most of the time the game looks for an animation by its place in the .arc file, and not by its name, so a new one in the middle would move all the others. The Demo files of the cutscenes don't have this problem.

## How to get a completely new animation into the game

- This tool makes the animation, but it doesn't change the code of the game. If you want to add a new move without replacing an old one, the code has to play it.
- For cutscenes you don't need any code. Save the animation into the Demo .arc file of the cutscene, then pick it in the cutscene with [WW-STB-Cutscene-Editor](https://github.com/Divinakra140/WW-STB-Cutscene-Editor).
- For everything else, you have to change the code of the character. For Link that's main.dol. Most other characters and enemies have their own .rel file.
- The code has to say which animation to play, when it starts, how fast it plays and what comes after it. It can find the animation by its place in the .arc file or by its name. The name is safer, because the place can change.
- If the code already plays an animation at the right moment, you may only have to change one number, so it plays yours instead.
- You can also save yours with the name of an animation the game never uses. Then the other animations stay in their place, but the code still has to play it.
- The code of the game is explained at [github.com/zeldaret/tww](https://github.com/zeldaret/tww).

## How to change the animations of Link

- Open Link.arc. His animations are in LkAnm.arc, LkD00.arc and LkD01.arc. If these files are in the same folder, the add-on finds them by itself.
- The game often takes his legs from one animation and his upper body from another one. When he just stands there, for example, the legs come from "waits" and the arms from "wait". If you change something and don't see it in the game, that's probably why.
- The game only has a small space in its memory for the animations of Link. The add-on tells you if yours may be too big. Then make it shorter or use fewer keys.
- You see all of Link, with his hair and his hands. His swords, shields and items are under "What it wears and holds", and so are his other hands. The game changes his hands in many animations, for example to a fist when he holds a sword.

## How to change colors over time

- A .bck file moves the bones. A .brk file changes the colors of a model over time, and it can also make something appear, disappear or glow. In Demo43.arc, for example, the stone around Ganondorf is there from the start, but you can't see it until its .brk file makes it appear.
- Open an animation first. Then pick a color animation under "Colors" in the panel. If one has the same name as the animation, it's picked by itself.
- Some models have colors that change but no bone animations, like the black boxes that fade the screen in cutscenes. For those, press "Open the colors" instead.
- Press "Change these colors". You see every color that this file moves, and its keys are in the timeline, like the keys of the bones.
- Go to a frame, pick a color or change the alpha, and press the button next to it to make a key. Press it again to take the key away. "Make keys by itself" also works for colors.
- Alpha says how much you see of something. Mostly 0 is invisible and 1 is all there, but for a few things it's the other way around, like the stone of Ganondorf. You see it right away in Blender.
- "Add a color" lists all the other colors of the model that you can change. A color can have the same name as another one with a different number, because the game mixes several colors for one material. Try them and look at the model.
- "Last color frame" is where the colors end. They can be longer or shorter than the animation.
- "New color animation" starts an empty one. The game only plays it if it has the name of an old one, or if a cutscene or the code of the game plays it. For cutscenes, you can do that in the text of [WW-STB-Cutscene-Editor](https://github.com/Divinakra140/WW-STB-Cutscene-Editor).
- "Save for the game" saves the colors together with the animation. If you didn't move any bones, the .bck stays exactly the way it was.
- In new versions of Blender, use the Material Preview view to see a smooth fade. The normal solid view shows it with small dots.

## How to add sounds

- Some animations have sounds inside, like the steps of Link. You see them as markers in the timeline. Move or delete them like any other marker.
- "Add a sound" adds one of the game's own sounds at the frame you are at.
- Some characters have their sounds in a separate .bas file, and many sounds come from the code of the game. Those are not shown and stay the way they are.

## How to put it into the game

- If you made a separate .arc file, copy it over the old one in files/res/Object of your extracted game. Keep a copy of the old one first.
- If you replaced the .arc file inside of your extracted game, it's already in there.
- Dolphin can play the extracted game right away if you open main.dol in the folder sys. To make an ISO again, use [GCFT](https://github.com/LagoLunatic/GCFT).
- Nothing extra is saved in your game folder, so it doesn't make your ISO bigger.
- If you used an older version, there can still be a folder that ends with "animations" in files/res/Object. The add-on goes on using it. You can also move it into your new animations folder, and the add-on finds it there.

## Good to know

- Some characters have hidden helper bones in Blender. They squash and stretch the model exactly like the game does. You don't need to do anything with them.
- Bones that you don't touch keep the exact numbers they had in the game.
- You can use your own controls, like IK or constraints. The add-on saves what you see. Just don't delete or rename the bones of the game.
- "More animations" adds the animations of another .arc file or a single .bck file to the list. They have to be made for a model with the same number of bones.
- In some cases the code of the game decides if an animation plays once or again and again, no matter what you pick here.
- This tool edits bones and colors. Faces that change and textures that move are in other kinds of files.
- If you made your own model, turn it into a .bdl file first, for example with [SuperBMD](https://github.com/RenolY2/SuperBMD). Then you can open it here.

## License

- You can use, change and share this tool for free. If you share a changed version, share its source under the same license too. The full text is in the file LICENSE, which is the GNU General Public License, version 3.

## Thank you

- Thank you to the people who decompile The Wind Waker. Their work shows how the game reads its animations and models. You find them at [github.com/zeldaret/tww](https://github.com/zeldaret/tww).
