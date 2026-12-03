const app = getApp();
const share = require('../../utils/share');

Page({
  data: {
    summary: {
      totalRecords: 0,
      avgCycleDays: 28,
      avgPeriodDays: 5,
      recentCycles: [],
      sportsStats: { yearBuckets: [], monthBuckets: [] }
    },
    // 运动统计视图状态
    sportsScope: 'year',        // 'year' | 'month'
    sportsBuckets: [],          // 当前 scope 对应的桶列表
    sportsBucketLabels: [],     // picker 用的 label 数组
    sportsActiveIndex: 0,       // picker 当前选中下标
    sportsActiveKey: '',        // 当前选中的桶 key（年/月）
    activeSportsBucket: null
  },

  async onShow() {
    share.enableShareMenu();
    // 先用本地缓存秒渲染，避免"暂无数据"闪烁；再拉云端刷新
    if (typeof app.getCachedInsights === 'function') {
      const cached = app.getCachedInsights();
      if (cached && cached.summary) {
        this.applyInsights(cached);
      }
    }
    const result = await app.getInsights();
    this.applyInsights(result);
  },

  applyInsights(result) {
    const summary = result.summary || this.data.summary;
    const scope = this.data.sportsScope;
    const view = this.pickSportsView(summary, scope, this.data.sportsActiveKey);
    this.setData({
      summary,
      ...view
    });
  },

  // 根据 summary + scope + 目标 key 选出当前显示的桶
  pickSportsView(summary, scope, preferredKey) {
    const stats = (summary && summary.sportsStats) || {};
    const buckets = scope === 'month'
      ? (stats.monthBuckets || [])
      : (stats.yearBuckets || []);
    if (!buckets.length) {
      return {
        sportsBuckets: [],
        sportsBucketLabels: [],
        sportsActiveIndex: 0,
        sportsActiveKey: '',
        activeSportsBucket: null
      };
    }
    let index = preferredKey ? buckets.findIndex((bucket) => bucket.key === preferredKey) : -1;
    if (index < 0) {
      index = 0;
    }
    const active = buckets[index];
    return {
      sportsBuckets: buckets,
      sportsBucketLabels: buckets.map((bucket) => bucket.label),
      sportsActiveIndex: index,
      sportsActiveKey: active.key,
      activeSportsBucket: active
    };
  },

  switchSportsScope(event) {
    const scope = event.currentTarget.dataset.scope;
    if (!scope || scope === this.data.sportsScope) {
      return;
    }
    const view = this.pickSportsView(this.data.summary, scope, '');
    this.setData({
      sportsScope: scope,
      ...view
    });
  },

  onSportsBucketChange(event) {
    const index = Number(event.detail.value);
    const bucket = this.data.sportsBuckets[index];
    if (!bucket) {
      return;
    }
    this.setData({
      sportsActiveIndex: index,
      sportsActiveKey: bucket.key,
      activeSportsBucket: bucket
    });
  },

  // 分享给好友
  onShareAppMessage() {
    return share.getShareMessage({ title: '姨妈记录 · 我的周期洞察' });
  },

  // 分享到朋友圈
  onShareTimeline() {
    return share.getShareMessage({ title: '姨妈记录 · 我的周期洞察' });
  }
});
