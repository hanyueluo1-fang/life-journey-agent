// 用真实 utils/demo.js 走一遍每个场景，打印弹窗内容
// 目的：证明改 SCENARIO 之后进入小程序真的能看到对应弹窗
const path = require('path');
const Module = require('module');
const { createMiniappRuntime } = require('./helpers/miniapp-runtime');
const ROOT = path.resolve(__dirname, '..');

const SCENARIOS = ['default', 'scene1', 'scene3', 'late'];

async function runScenario(scenario) {
  // 清 require cache（demo.js 顶层读 SCENARIO 常量，只在 require 时执行一次）
  Object.keys(require.cache).forEach((k) => { delete require.cache[k]; });

  // 猴补丁 utils/demo.js：把它源码里 `const SCENARIO = 'xxx'` 替换成当前场景
  const demoPath = path.join(ROOT, 'utils', 'demo.js');
  const origResolve = Module._resolveFilename;
  const origLoad = require.extensions['.js'];
  const fs = require('fs');
  const srcOrig = fs.readFileSync(demoPath, 'utf8');
  const srcPatched = srcOrig.replace(
    /const SCENARIO = '[^']+';/,
    `const SCENARIO = '${scenario}';`
  );
  const tmpPath = path.join(ROOT, 'utils', `.demo.${scenario}.js`);
  fs.writeFileSync(tmpPath, srcPatched);
  // 让 utils/api.js 加载我们的临时文件
  Module._resolveFilename = function (request, parent, ...rest) {
    if (request === './demo' && parent && parent.filename && parent.filename.endsWith('api.js')) {
      return tmpPath;
    }
    return origResolve.call(this, request, parent, ...rest);
  };

  try {
    const rt = createMiniappRuntime(ROOT);
    const { wxState, loadPage, sleep } = rt;
    const record = loadPage('pages/record/index.js');
    await record.onLoad();
    await sleep(20);
    // 模拟切进 tab
    wxState.modalCalls.length = 0;
    await record.onShow();
    await sleep(50);

    console.log(`\n=== SCENARIO='${scenario}' ===`);
    console.log(`  daysSinceLastStart / remindBefore（预置）见 utils/demo.js`);
    if (wxState.modalCalls.length === 0) {
      console.log('  → 打开记录页：无弹窗');
    } else {
      const m = wxState.modalCalls[0];
      console.log(`  → 打开记录页：弹窗`);
      console.log(`     标题：${m.title}`);
      console.log(`     内容：${m.content}`);
    }
  } finally {
    Module._resolveFilename = origResolve;
    try { fs.unlinkSync(tmpPath); } catch (e) {}
  }
}

(async () => {
  for (const s of SCENARIOS) {
    await runScenario(s);
  }
  console.log('\n以上四种场景都在开发者工具里可以「所见即所得」——改 SCENARIO 后清缓存重编译即可。');
})();
