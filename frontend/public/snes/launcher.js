(function () {
  const screen = document.getElementById('snes-screen');
  const gameContainer = document.getElementById('game');
  const context = screen.getContext('2d', { alpha: false });

  let currentRom = null;
  let loaderScript = null;
  let gameUrl = null;
  let sharedAudioContext = null;
  let audioDestination = null;
  let audioCaptureGain = null;
  let keepAlive = null;
  let emulatorVolume = 1;
  let emulatorPaused = false;
  let localMask = 0;
  let remoteMask = 0;
  let lastSimulatedMasks = [0, 0];
  let statusText = 'SNES ready';
  const raClient = window.OSGRetroAchievements?.create({
    system: 'snes', getCore: () => window.EJS_emulator?.gameManager?.Module,
  });
  const autoScores = window.OSGAutoScores?.create({
    system: 'snes', getCore: () => window.EJS_emulator?.gameManager?.Module,
  });
  // Automatic scoreboards share every lifecycle call the achievements client already gets.
  const achievements = window.OSGAutoScores?.combine(raClient, autoScores) ?? raClient;
  const ROM_RELOAD_CACHE = 'oldstylegaming-snes-rom-reload-v1';
  const ROM_RELOAD_REQUEST = `${window.location.origin}/__snes-rom-reload__`;

  const OriginalAudioContext = window.AudioContext || window.webkitAudioContext;

  function drawStatus(main, sub = '') {
    statusText = main;
    context.fillStyle = '#000';
    context.fillRect(0, 0, screen.width, screen.height);
    context.fillStyle = '#fff';
    context.textAlign = 'center';
    context.textBaseline = 'middle';
    context.font = '700 34px system-ui, sans-serif';
    context.fillText(main, screen.width / 2, screen.height / 2 - 18);
    if (sub) {
      context.fillStyle = '#bcc4cf';
      context.font = '22px system-ui, sans-serif';
      context.fillText(sub, screen.width / 2, screen.height / 2 + 24);
    }
  }

  function ensureAudio() {
    if (!OriginalAudioContext) return null;
    if (!sharedAudioContext) {
      sharedAudioContext = new OriginalAudioContext({ latencyHint: 'playback' });
    }
    if (!audioDestination) {
      audioDestination = sharedAudioContext.createMediaStreamDestination();
      audioCaptureGain = sharedAudioContext.createGain();
      audioCaptureGain.gain.value = emulatorVolume;
      audioCaptureGain.connect(audioDestination);
      keepAlive = sharedAudioContext.createOscillator();
      const gain = sharedAudioContext.createGain();
      gain.gain.value = 0;
      keepAlive.connect(gain).connect(audioCaptureGain);
      keepAlive.start();
    }
    return sharedAudioContext;
  }

  if (OriginalAudioContext) {
    function SharedAudioContext(...args) {
      if (!sharedAudioContext) {
        sharedAudioContext = args.length
          ? new OriginalAudioContext(...args)
          : new OriginalAudioContext({ latencyHint: 'playback' });
      }
      ensureAudio();
      return sharedAudioContext;
    }

    SharedAudioContext.prototype = OriginalAudioContext.prototype;
    window.AudioContext = SharedAudioContext;
    window.webkitAudioContext = SharedAudioContext;

    const originalConnect = window.AudioNode?.prototype?.connect;
    if (originalConnect && !window.__oldStyleSnesAudioPatched) {
      window.__oldStyleSnesAudioPatched = true;
      window.AudioNode.prototype.connect = function patchedConnect(destination, ...args) {
        const result = originalConnect.call(this, destination, ...args);
        if (
          audioDestination
          && destination === sharedAudioContext?.destination
          && this !== audioDestination
        ) {
          try {
            originalConnect.call(this, audioCaptureGain || audioDestination);
          } catch {
            // Some nodes only allow one output. The main audio path should keep working.
          }
        }
        return result;
      };
    }
  }

  window.getSnesAudioStream = function getSnesAudioStream() {
    const audioContext = ensureAudio();
    audioContext?.resume?.().catch(() => {});
    return audioDestination?.stream || null;
  };

  function setEmulatorVolume(volume) {
    emulatorVolume = Math.min(1, Math.max(0, Number(volume) || 0));
    window.EJS_volume = emulatorVolume;
    if (audioCaptureGain && sharedAudioContext) {
      audioCaptureGain.gain.setValueAtTime(emulatorPaused ? 0 : emulatorVolume, sharedAudioContext.currentTime);
    }
    window.EJS_emulator?.setVolume?.(emulatorPaused ? 0 : emulatorVolume);
  }

  function setEmulatorPaused(paused) {
    emulatorPaused = Boolean(paused);
    setMask(1, 0);
    setMask(2, 0);
    if (emulatorPaused) {
      window.EJS_emulator?.pause?.(true);
    } else {
      window.EJS_emulator?.play?.(true);
    }
    setEmulatorVolume(emulatorVolume);
  }

  function maskToButtons(mask) {
    const buttons = new Array(16).fill(false);
    buttons[12] = Boolean(mask & 1);
    buttons[13] = Boolean(mask & 2);
    buttons[14] = Boolean(mask & 4);
    buttons[15] = Boolean(mask & 8);
    buttons[0] = Boolean(mask & 16); // B
    buttons[1] = Boolean(mask & 32); // Y
    buttons[9] = Boolean(mask & 64); // Start
    buttons[2] = Boolean(mask & 128); // A
    buttons[3] = Boolean(mask & 256); // X
    buttons[8] = Boolean(mask & 512); // Select
    buttons[4] = Boolean(mask & 1024); // L
    buttons[5] = Boolean(mask & 2048); // R
    return buttons;
  }

  function buildPad(index, mask) {
    const pressedButtons = maskToButtons(mask);
    return {
      id: `Old Style SNES Pad ${index + 1}`,
      index,
      connected: true,
      mapping: 'standard',
      timestamp: performance.now(),
      axes: [0, 0, 0, 0],
      buttons: pressedButtons.map((pressed) => ({
        pressed,
        touched: pressed,
        value: pressed ? 1 : 0,
      })),
    };
  }

  const originalGetGamepads = navigator.getGamepads?.bind(navigator);
  Object.defineProperty(navigator, 'getGamepads', {
    configurable: true,
    value() {
      const nativePads = originalGetGamepads ? Array.from(originalGetGamepads()) : [];
      nativePads[0] = buildPad(0, localMask);
      nativePads[1] = buildPad(1, remoteMask);
      return nativePads;
    },
  });

  function simulateMask(playerIndex, nextMask) {
    const emulator = window.EJS_emulator;
    const manager = emulator?.gameManager;

    if (!emulator?.started || !manager?.simulateInput) return;

    const previous = lastSimulatedMasks[playerIndex] || 0;
    const mappings = [
      [1, 4],
      [2, 5],
      [4, 6],
      [8, 7],
      [16, 8],
      [32, 0],
      [64, 3],
      [128, 9],
      [256, 1],
      [512, 2],
      [1024, 10],
      [2048, 11],
    ];

    mappings.forEach(([bit, button]) => {
      const wasPressed = Boolean(previous & bit);
      const isPressed = Boolean(nextMask & bit);
      if (wasPressed !== isPressed) {
        manager.simulateInput(playerIndex, button, isPressed ? 1 : 0);
      }
    });

    lastSimulatedMasks[playerIndex] = nextMask;
  }

  function setMask(player, mask) {
    if (player === 1) {
      localMask = mask;
      simulateMask(0, mask);
    } else {
      remoteMask = mask;
      simulateMask(1, mask);
    }
  }

  function keyToMaskBit(key) {
    switch (key) {
      case 'ArrowUp':
      case 'q':
      case 'Q':
        return 1;
      case 'ArrowDown':
      case 'a':
      case 'A':
        return 2;
      case 'ArrowLeft':
      case 'o':
      case 'O':
        return 4;
      case 'ArrowRight':
      case 'p':
      case 'P':
        return 8;
      case 'x':
      case 'X':
      case 'f':
      case 'F':
        return 16;
      case 'z':
      case 'Z':
      case 'g':
      case 'G':
        return 32;
      case 'Enter':
        return 64;
      case 'v':
      case 'V':
        return 128;
      case 's':
      case 'S':
        return 256;
      case 'c':
      case 'C':
        return 512;
      case 'r':
      case 'R':
        return 1024;
      case 'e':
      case 'E':
        return 2048;
      default:
        return 0;
    }
  }

  function handleKeyInput(player, key, action) {
    const bit = keyToMaskBit(key);
    if (!bit) return;

    const current = player === 1 ? localMask : remoteMask;
    const next = action === 'down' ? current | bit : current & ~bit;
    setMask(player, next);
  }

  function clearGameContainer() {
    achievements?.stop('Waiting for a SNES game…');
    const previousModule = window.EJS_emulator?.gameManager?.Module;
    if (previousModule) previousModule.osgRAFrame = null;
    try {
      window.EJS_emulator?.gameManager?.clearEJSResetTimer?.();
      window.EJS_emulator?.gamepad?.terminate?.();
    } catch {}

    gameContainer.innerHTML = '';
    window.EJS_emulator = null;
    lastSimulatedMasks = [0, 0];
    if (loaderScript) {
      loaderScript.remove();
      loaderScript = null;
    }
    if (gameUrl) {
      URL.revokeObjectURL(gameUrl);
      gameUrl = null;
    }
  }

  function configureEmulator(fileName, romUrl) {
    window.EJS_DEBUG_XX = true;
    window.EJS_player = '#game';
    window.EJS_core = 'snes';
    window.EJS_gameName = fileName;
    window.EJS_gameUrl = romUrl;
    window.EJS_pathtodata = '/emulatorjs/data/';
    window.EJS_paths = {
      'emulator.js': '/emulatorjs/data/src/emulator.js',
      'emulator.css': '/emulatorjs/data/emulator.css',
      'cache.js': '/emulatorjs/data/src/cache.js',
      'compression.js': '/emulatorjs/data/src/compression.js',
      'consts.js': '/emulatorjs/data/src/consts.js',
      'GameManager.js': '/emulatorjs/data/src/GameManager.js',
      'gamepad.js': '/emulatorjs/data/src/gamepad.js',
      'license.js': '/emulatorjs/data/src/license.js',
      'netplay.js': '/emulatorjs/data/src/netplay.js',
      'setup.js': '/emulatorjs/data/src/setup.js',
      'shaders.js': '/emulatorjs/data/src/shaders.js',
      'storage.js': '/emulatorjs/data/src/storage.js',
      'utils.js': '/emulatorjs/data/src/utils.js',
      'nipplejs.js': '/emulatorjs/data/src/vendor/nipplejs.js',
      'socket.io.min.js': '/emulatorjs/data/src/vendor/socket.io.min.js',
      'snes9x-wasm.data': '/snes/snes9x-ra-wasm.data?v=2026-10-31-ra-1',
      'snes9x-legacy-wasm.data': '/snes/snes9x-ra-legacy-wasm.data?v=2026-10-31-ra-1',
    };
    // EmulatorJS appends a report version to core filenames before consulting
    // filePaths. Resolve that query without changing other systems' loaders.
    window.EJS_paths = new Proxy(window.EJS_paths, {
      get(target, key, receiver) {
        const clean = typeof key === 'string' ? key.split('?')[0] : key;
        return Object.hasOwn(target, clean) ? target[clean] : Reflect.get(target, key, receiver);
      },
    });
    window.EJS_startOnLoaded = true;
    window.EJS_threads = false;
    window.EJS_forceLegacyCores = false;
    window.EJS_disableAutoLang = false;
    window.EJS_disableLocalStorage = true;
    window.EJS_volume = 1;
    window.EJS_retroarchOpts = [{
      title: 'Audio Latency',
      name: 'audio_latency',
      options: { 128: '128 ms' },
      default: '128',
      isString: false,
    }];
    window.EJS_backgroundColor = '#000';
    window.EJS_color = '#2f8f76';
    window.EJS_alignStartButton = 'center';
    window.EJS_defaultControls = {
      0: {
        0: { value: 'z', value2: 'BUTTON_2' },
        1: { value: 's', value2: 'BUTTON_4' },
        2: { value: 'c', value2: 'SELECT' },
        3: { value: 'enter', value2: 'START' },
        4: { value: 'up arrow', value2: 'DPAD_UP' },
        5: { value: 'down arrow', value2: 'DPAD_DOWN' },
        6: { value: 'left arrow', value2: 'DPAD_LEFT' },
        7: { value: 'right arrow', value2: 'DPAD_RIGHT' },
        8: { value: 'x', value2: 'BUTTON_1' },
        9: { value: 'v', value2: 'BUTTON_3' },
        10: { value: 'r', value2: 'LEFT_TOP_SHOULDER' },
        11: { value: 'e', value2: 'RIGHT_TOP_SHOULDER' },
      },
      1: {
        0: { value: 'g', value2: 'BUTTON_2' },
        1: { value: 'j', value2: 'BUTTON_4' },
        2: { value: 'n', value2: 'SELECT' },
        3: { value: 'enter', value2: 'START' },
        4: { value: 'q', value2: 'DPAD_UP' },
        5: { value: 'a', value2: 'DPAD_DOWN' },
        6: { value: 'o', value2: 'DPAD_LEFT' },
        7: { value: 'p', value2: 'DPAD_RIGHT' },
        8: { value: 'f', value2: 'BUTTON_1' },
        9: { value: 'h', value2: 'BUTTON_3' },
        10: { value: 'y', value2: 'LEFT_TOP_SHOULDER' },
        11: { value: 'u', value2: 'RIGHT_TOP_SHOULDER' },
      },
    };
    // The room page supplies the on-screen touch controls (and hides them when a controller is
    // connected). Turn EmulatorJS's own virtual gamepad off so the two never overlap.
    window.EJS_defaultOptions = { ...(window.EJS_defaultOptions || {}), 'virtual-gamepad': 'disabled' };
    {
      const hideBuiltInPad = document.createElement('style');
      hideBuiltInPad.textContent = '.ejs_virtualGamepad_parent{display:none!important}';
      document.head.appendChild(hideBuiltInPad);
    }
    window.EJS_Buttons = {
      playPause: false,
      restart: false,
      mute: false,
      settings: false,
      fullscreen: false,
      saveState: false,
      loadState: false,
      screenRecord: false,
      gamepad: false,
      cheat: false,
      volumeSlider: false,
      saveSavFiles: false,
      loadSavFiles: false,
      quickSave: false,
      quickLoad: false,
      screenshot: false,
      cacheManager: false,
    };

    window.EJS_ready = () => {
      console.log('Old Style Gaming SNES: EmulatorJS ready');
    };
    window.EJS_onGameStart = () => {
      console.log('Old Style Gaming SNES: game started');
      window.OSGAutoScores?.watchEmulatorJs(window.EJS_emulator?.gameManager, autoScores);
      statusText = '';
      const emulator = window.EJS_emulator;
      const module = emulator?.gameManager?.Module;
      if (window.OSGRetroAchievements?.attachSnesFrames(module, achievements, () => emulatorPaused || emulator.paused)) {
        achievements?.started();
      } else {
        achievements?.stop('SNES achievement memory is unavailable. Refresh the room to load the latest runtime.');
      }
    };
    window.EJS_onExit = () => {
      achievements?.stop('SNES stopped. Load a game to resume achievements.');
      drawStatus('SNES stopped', fileName);
    };
  }

  async function loadCurrentRom() {
    if (!currentRom) {
      drawStatus('SNES ready', 'Load a SNES ROM from the room');
      return;
    }

    ensureAudio()?.resume?.().catch(() => {});
    drawStatus('Checking SNES runtime', currentRom.fileName);
    try {
      await preflightEmulatorJs();
    } catch (error) {
      drawStatus('SNES runtime missing', error.message);
      return;
    }

    clearGameContainer();
    achievements?.romLoaded(currentRom.bytes);
    const gameBlob = new Blob([currentRom.bytes], { type: 'application/octet-stream' });
    gameUrl = URL.createObjectURL(gameBlob);
    configureEmulator(currentRom.fileName, gameUrl);
    drawStatus('Loading SNES', currentRom.fileName);

    loaderScript = document.createElement('script');
    loaderScript.src = `/emulatorjs/data/loader.js?v=${Date.now()}`;
    loaderScript.async = true;
    loaderScript.onerror = () => drawStatus('SNES failed to load', 'Could not load EmulatorJS');
    document.body.appendChild(loaderScript);
  }

  async function saveRomForCleanReload(rom) {
    if (!('caches' in window)) return false;
    const cache = await caches.open(ROM_RELOAD_CACHE);
    await cache.put(ROM_RELOAD_REQUEST, new Response(new Blob([rom.bytes]), {
      headers: {
        'Content-Type': 'application/octet-stream',
        'X-OldStyle-File-Name': encodeURIComponent(rom.fileName),
      },
    }));
    return true;
  }

  async function takeRomAfterCleanReload() {
    if (!('caches' in window)) return null;
    const cache = await caches.open(ROM_RELOAD_CACHE);
    const response = await cache.match(ROM_RELOAD_REQUEST);
    if (!response) return null;
    await cache.delete(ROM_RELOAD_REQUEST);
    return {
      fileName: decodeURIComponent(response.headers.get('X-OldStyle-File-Name') || 'game.sfc'),
      bytes: new Uint8Array(await response.arrayBuffer()),
    };
  }

  async function preflightEmulatorJs() {
    const required = [
      '/emulatorjs/data/loader.js',
      '/emulatorjs/data/src/emulator.js',
      '/emulatorjs/data/src/compression.js',
      '/emulatorjs/data/compression/extractzip.js',
      '/emulatorjs/data/compression/extract7z.js',
      '/snes/snes9x-ra-wasm.data',
      '/snes/snes9x-ra-legacy-wasm.data',
    ];

    for (const path of required) {
      const response = await fetch(`${path}?v=${Date.now()}`, { cache: 'no-store' });
      const contentType = response.headers.get('content-type') || '';

      if (!response.ok || contentType.includes('text/html')) {
        throw new Error(`${path} returned ${response.status || 'HTML'}`);
      }
    }
  }

  window.addEventListener('error', (event) => {
    const where = event.filename ? `${event.filename.split('/').slice(-3).join('/')} ${event.lineno || ''}`.trim() : '';
    const message = [event.message || 'Check browser console', where].filter(Boolean).join(' - ');
    console.error('Old Style Gaming SNES error:', event.error || event.message, event.filename);
    drawStatus('SNES error', message);
  });

  window.addEventListener('unhandledrejection', (event) => {
    console.error('Old Style Gaming SNES promise error:', event.reason);
    drawStatus('SNES error', event.reason?.message || 'Check browser console');
  });

  function mirrorEmulatorCanvas() {
    const gameCanvas = gameContainer.querySelector('canvas');

    if (gameCanvas && gameCanvas.width && gameCanvas.height) {
      context.fillStyle = '#000';
      context.fillRect(0, 0, screen.width, screen.height);

      const scale = Math.min(screen.width / gameCanvas.width, screen.height / gameCanvas.height);
      const width = gameCanvas.width * scale;
      const height = gameCanvas.height * scale;
      const x = (screen.width - width) / 2;
      const y = (screen.height - height) / 2;

      context.imageSmoothingEnabled = false;
      context.drawImage(gameCanvas, x, y, width, height);
    } else if (statusText) {
      // Keep the last status frame visible until the core creates its own canvas.
    }

    requestAnimationFrame(mirrorEmulatorCanvas);
  }

  window.addEventListener('message', (event) => {
    if (event.origin !== window.location.origin || event.source !== window.parent) return;

    const message = event.data || {};
    if (message.type === 'snes_start') {
      window.getSnesAudioStream();
      return;
    }

    if (message.type === 'snes_autoload') {
      const nextRom = {
        fileName: message.fileName || 'game.sfc',
        bytes: new Uint8Array(message.bytes || []),
      };
      if (loaderScript || window.EJS_emulator) {
        achievements?.stop('Changing SNES game…');
        saveRomForCleanReload(nextRom).then((saved) => {
          if (saved) window.location.reload();
          else drawStatus('Could not change SNES game', 'Browser cache storage is unavailable');
        });
      } else {
        currentRom = nextRom;
        loadCurrentRom();
      }
      return;
    }

    if (message.type === 'snes_reset') {
      if (window.EJS_emulator?.started) {
        achievements?.reset();
        window.EJS_emulator.gameManager.restart();
        setMask(1, 0); setMask(2, 0);
      } else loadCurrentRom();
      return;
    }

    if (message.type === 'amstrad_audio_unlock') {
      window.getSnesAudioStream();
      return;
    }

    if (message.type === 'emulator_set_volume') {
      setEmulatorVolume(message.volume);
      return;
    }

    if (message.type === 'emulator_set_paused') {
      setEmulatorPaused(message.paused);
      return;
    }

    if (message.type === 'amstrad_remote_joystick') {
      setMask(message.player || 1, Number(message.mask) || 0);
      return;
    }

    if (message.type === 'amstrad_remote_input' || message.type === 'amstrad_remote_control') {
      handleKeyInput(message.player || 1, message.key, message.action);
    }
  });

  screen.addEventListener('pointerdown', () => {
    window.getSnesAudioStream();
    window.focus();
  });

  drawStatus('SNES ready', 'Load a SNES ROM from the room');
  takeRomAfterCleanReload().then((savedRom) => {
    if (!savedRom || currentRom) return;
    currentRom = savedRom;
    loadCurrentRom();
  }).catch((error) => drawStatus('Could not restore SNES game', error.message));
  mirrorEmulatorCanvas();
})();
