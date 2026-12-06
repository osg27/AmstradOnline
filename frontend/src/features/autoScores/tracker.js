import { decodeVariable, evaluateGameOver } from './codec';

// Run attribution rules. A score is only ever submitted for a run that this tracker
// watched from a fresh start:
//   waiting  Nothing counts yet. A run starts only when the score reads exactly 0
//            while the game-over condition is false, so stale RAM from a previous
//            game, a reset, or a half-played game never becomes "the current run".
//   running  The score may only rise (an improved score is also checkpointed every ~15s). Any decrease, an out-of-range value, a loaded
//            save state, rewind, cheat, or reset ends the run without submitting.
//   ended    The game-over condition held on consecutive samples. The final score is
//            submitted once it has stopped changing, when the player continues or
//            starts again, or when the game is reset/closed after game over.
export const SAMPLE_INTERVAL_FRAMES = 6;
const DONE_CONFIRMATIONS = 2;
const STABLE_SAMPLES = 20; // ~2 seconds at 60 fps
// A run still in progress is saved this often (about 15 seconds at 60 fps) when the score
// has improved, so leaving the game before game over does not lose it.
const CHECKPOINT_FRAMES = 900;
const MIN_CHECKPOINT_FRAMES = 600;

export class AutoScoreTracker {
  constructor({ definition, readBytes, submit, onChange, sampleInterval = SAMPLE_INTERVAL_FRAMES, stableSamples = STABLE_SAMPLES }) {
    this.definition = definition;
    this.readBytes = readBytes;
    this.submitScore = submit;
    this.onChange = onChange || (() => {});
    this.sampleInterval = sampleInterval;
    this.stableSamples = stableSamples;
    this.locked = false;
    this.frames = 0;
    this.submitted = 0;
    this.#waiting('Waiting for a new game');
  }

  #readValue(variable) {
    return decodeVariable(this.readBytes(variable), variable);
  }

  #emit() {
    this.onChange({ state: this.state, reason: this.reason, score: this.last, submitted: this.submitted });
  }

  #waiting(reason) {
    this.state = 'waiting';
    this.reason = reason;
    this.last = 0;
    this.runFrames = 0;
    this.lastCheckpoint = 0;
    this.doneCount = 0;
    this.finalScore = 0;
    this.stable = 0;
    this.#emit();
  }

  // Ends the current run without submitting (state loads, rewind, cheats, decreases).
  invalidate(reason, { permanent = false } = {}) {
    if (permanent) this.locked = true;
    this.#waiting(this.locked ? 'Disabled: cheats or save states were used' : reason);
  }

  // Emulator reset or game closing: keep a legitimately finished score, drop anything else.
  reset(reason = 'Waiting for a new game') {
    this.#flush();
    this.#waiting(reason);
  }

  #flush() {
    if (this.state === 'ended' && this.finalScore > this.submitted) this.#send(this.finalScore);
  }

  #send(score) {
    this.submitted = Math.max(this.submitted, score);
    this.submitScore({ score, started_at_zero: true, run_frames: this.runFrames });
    this.#emit();
  }

  frame() {
    this.frames += 1;
    if (this.frames % this.sampleInterval === 0) this.sample();
  }

  sample() {
    const { definition } = this;
    const rawScore = this.#readValue(definition.score);
    const score = rawScore === null ? null : rawScore * (definition.multiplier || 1);
    const done = evaluateGameOver(definition.gameover, (variable) => this.#readValue(variable));
    if (score === null || done === null) return;
    if (this.state === 'waiting') {
      if (!this.locked && score === 0 && !done) {
        this.state = 'running';
        this.reason = 'Tracking this game';
        this.last = 0;
        this.submitted = 0;
        this.runFrames = 0;
        this.lastCheckpoint = 0;
        this.doneCount = 0;
        this.#emit();
      }
      return;
    }
    this.runFrames += this.sampleInterval;
    if (score > definition.max_score || score < 0) return this.invalidate('Score read out of range');

    if (this.state === 'running') {
      if (score < this.last) return this.invalidate('Score went down: run discarded');
      const changed = score !== this.last;
      this.last = score;
      this.doneCount = done ? this.doneCount + 1 : 0;
      if (this.doneCount >= DONE_CONFIRMATIONS && this.last > 0) {
        this.state = 'ended';
        this.reason = 'Game over';
        this.finalScore = this.last;
        this.stable = 0;
        this.#emit();
      } else {
        if (this.last > this.submitted && this.runFrames >= MIN_CHECKPOINT_FRAMES
          && this.runFrames - this.lastCheckpoint >= CHECKPOINT_FRAMES) {
          this.lastCheckpoint = this.runFrames;
          this.#send(this.last);
        } else if (changed) this.#emit();
      }
      return;
    }

    // ended
    if (score < this.finalScore) {
      // The game wiped its RAM after game over (new game or title screen): that is the
      // normal end of a finished run. Any other decrease is not a trustworthy run.
      if (score === 0) { this.#flush(); return this.#waiting('Waiting for a new game'); }
      return this.invalidate('Score went down: run discarded');
    }
    if (score > this.finalScore) { this.finalScore = score; this.stable = 0; this.last = score; this.#emit(); }
    else this.stable += 1;
    if (!done) {
      // The player continued: submit what they had and keep tracking the same run.
      this.#flush();
      this.state = 'running';
      this.reason = 'Tracking this game';
      this.doneCount = 0;
      this.#emit();
    } else if (this.stable >= this.stableSamples) this.#flush();
  }
}
