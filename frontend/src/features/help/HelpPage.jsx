import React, { useState } from 'react';
import { Link } from 'react-router-dom';
import AppShell from '../../components/AppShell';
import './help.css';

const GUIDES = [
  {
    id: 'start', icon: 'bi-rocket-takeoff-fill', title: 'Your first game',
    lede: 'From a blank account to playing in about two minutes.',
    steps: [
      ['Open the Library', 'Choose the machines you grew up with, then link the folder where you keep each system’s game files.'],
      ['Let it find your games', 'Games appear with their box art. Your files are read in your browser and never uploaded.'],
      ['Press Play', 'Open any game and choose Play. The emulator starts in a room that is only yours until someone joins.'],
    ],
  },
  {
    id: 'friends', icon: 'bi-people-fill', title: 'Play with a friend',
    lede: 'Rooms work for two players online. No installs for your friend.',
    steps: [
      ['Start a room', 'Open a game and choose to play online. You get a short room code.'],
      ['Share the code', 'Send the code to your friend, or invite them straight from the Friends page.'],
      ['Friend joins', 'They press “Join with code” at the top of any page and type it in. They do not need the game files; you run the game and they play over the connection.'],
    ],
  },
  {
    id: 'party', icon: 'bi-joystick', title: 'Party Mode',
    lede: 'Take turns with a group on a single machine.',
    steps: [
      ['Pick a supported system', 'Party Mode is available on Amstrad CPC, Commodore 64 and arcade cabinets.'],
      ['Start the room', 'Choose Party Mode when you create the room, then share the code.'],
      ['Take turns', 'Everyone watches and plays in turn. The host runs the game.'],
    ],
  },
  {
    id: 'compete', icon: 'bi-trophy-fill', title: 'Tournaments and scores',
    lede: 'Climb a leaderboard and show off.',
    steps: [
      ['Open Compete', 'See what is on now and what is coming up. A number on the tab means tournaments you have not joined yet.'],
      ['Join and play', 'Join a tournament, then play the game it uses.'],
      ['Submit your score', 'Scores are submitted from the game. Check the board to see where you rank.'],
    ],
  },
  {
    id: 'link', icon: 'bi-link-45deg', title: 'Link Games',
    lede: 'Two machines connected, like a real link cable.',
    steps: [
      ['Open Link Games', 'Find the shared games that support linked play.'],
      ['Host a room', 'Choose a game, host a room and share its code. Both players load the same disk automatically.'],
      ['Have your system files ready', 'Amiga games use your saved Kickstart. Atari ST games use your saved TOS, or the built-in EmuTOS. Link Play is still in testing, so compatibility varies.'],
    ],
  },
];

const FAQ = [
  ['Do I have to upload my games?', 'No. Your game files are read in your browser and stay on your computer. The site only remembers things like titles and box art to show you.'],
  ['Where do I get games?', 'Use games you own. The site does not provide commercial game files.'],
  ['My friend can’t join my room.', 'Check the room code, and the password if you set one. If it still fails, try a different browser or network.'],
  ['The game is slow or stutters.', 'Close other tabs and heavy programs. In a room, the person hosting runs the game, so the best computer should host.'],
  ['My controller isn’t working.', 'Press a button on it while the page is open so the browser notices it. If it still isn’t picked up, try unplugging and reconnecting it.'],
  ['I never got the verification email.', 'Check spam first, then use the resend link on the sign-in page.'],
  ['Which systems are supported?', 'Amstrad CPC, ZX Spectrum, Commodore 64, MSX, Atari ST, Amiga, Sharp X68000, Master System, NES, Mega Drive, SNES, PC Engine, PlayStation and MAME arcade. What a given system can do (Party Mode, achievements) varies.'],
];

const TIPS = [
  ['bi-box-arrow-in-right', 'Join with code', 'Use the button at the top of any page to jump into a friend’s room.'],
  ['bi-folder-fill', 'Manage game files', 'In your account menu: add, remove or re-link folders.'],
  ['bi-chat-square-text-fill', 'Feedback', 'Found a bug or have an idea? Tell us from your account menu.'],
];

function FaqItem({ question, answer }) {
  const [open, setOpen] = useState(false);
  return (
    <div className={`osg-faq-item ${open ? 'is-open' : ''}`}>
      <button type="button" className="osg-faq-q" aria-expanded={open} onClick={() => setOpen((value) => !value)}>
        <span>{question}</span>
        <i className="bi bi-chevron-down" aria-hidden="true" />
      </button>
      {open ? <p className="osg-faq-a">{answer}</p> : null}
    </div>
  );
}

export default function HelpPage() {
  const [active, setActive] = useState(GUIDES[0].id);
  const guide = GUIDES.find((item) => item.id === active) || GUIDES[0];

  return (
    <AppShell>
      <div className="osg-help">
        <div className="osg-page-head">
          <span className="osg-eyebrow">Help</span>
          <h1>How it works</h1>
          <p>Pick a topic for a quick walk-through. Short answers are at the bottom.</p>
        </div>

        <div className="osg-help-grid">
          <div className="osg-help-tabs" role="tablist" aria-label="Guides">
            {GUIDES.map((item) => (
              <button
                key={item.id}
                type="button"
                role="tab"
                aria-selected={item.id === active}
                className="osg-help-tab"
                onClick={() => setActive(item.id)}
              >
                <i className={`bi ${item.icon}`} aria-hidden="true" />
                <span>{item.title}</span>
              </button>
            ))}
          </div>

          <article className="osg-help-guide" role="tabpanel" key={guide.id}>
            <h2>{guide.title}</h2>
            <p className="osg-help-lede">{guide.lede}</p>
            <ol className="osg-help-steps">
              {guide.steps.map(([title, text]) => (
                <li key={title}><strong>{title}</strong><p>{text}</p></li>
              ))}
            </ol>
          </article>
        </div>

        <section className="osg-help-tips" aria-label="Handy things to know">
          {TIPS.map(([icon, title, text]) => (
            <div key={title} className="osg-help-tip">
              <i className={`bi ${icon}`} aria-hidden="true" />
              <div><strong>{title}</strong><p>{text}</p></div>
            </div>
          ))}
        </section>

        <section className="osg-help-faq" aria-labelledby="osg-faq-title">
          <h2 id="osg-faq-title">Quick answers</h2>
          {FAQ.map(([question, answer]) => <FaqItem key={question} question={question} answer={answer} />)}
        </section>

        <p className="osg-help-foot">Still stuck? <Link to="/feedback">Send us feedback</Link>.</p>
      </div>
    </AppShell>
  );
}
