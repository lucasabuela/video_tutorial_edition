1. At the start of each step, the CentraleSupélec mascot says the step's title in a speech bubble, like a comic character. It replaces any title box.
   - The mascot is `assets/mascot.png` (326x480, transparent background): do not redraw, crop, flip or recolour it. Show it about 190 px high, whole, near a bottom corner of the screen.
   - The bubble is white, with a 3 px #4A0F22 outline, rounded corners and a tail that points to the mascot's mouth. Its text is the step's title only, in #4A0F22, bold, about 28 px, on one or two lines. Nothing touches the edge of the bubble or of the screen.
   - The mascot slides in, then the bubble pops up from its tail; both leave together after about 3.5 s. Keep the movements small and smooth: 0.4 to 0.5 s each, with gentle easing. Same size and style for every step.
   - They are above the video and never zoomed with it. Choose the left or right corner at each step so that they hide neither the mouse pointer, nor what the voice talks about.
