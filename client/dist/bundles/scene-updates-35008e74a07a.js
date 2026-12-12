const BATTLE_UI_INTERVAL = 80;

export class SceneUpdates {
  constructor(publish) {
    this.publish = publish;
    this.timer = null;
  }

  update(state, result) {
    const play = state.play;
    const scene = state.phase === 'ready' && play.phase === 'scene' ? play.scene : null;
    const sameScene = scene && scene === this.scene && play.render === this.render &&
      play.busy === this.busy && play.error === this.error && result === this.result;

    if (sameScene) {
      this.timer ??= setTimeout(() => {
        this.timer = null;
        this.publish();
      }, BATTLE_UI_INTERVAL);
      return;
    }

    clearTimeout(this.timer);
    this.timer = null;
    this.scene = scene;
    this.render = play.render;
    this.busy = play.busy;
    this.error = play.error;
    this.result = result;
    this.publish();
  }
}
