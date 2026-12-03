const app = getApp();
const { buildMonthModel, summarizeRecord } = require('../../lib/cycle');
const { SPORT_MAP, SPORT_CATALOG, getSportUnit, getSportUnitLabel } = require('../../lib/sports');
const { addMonths, formatDate, formatLongDate, formatMonthKey, toDate } = require('../../lib/date');
const share = require('../../utils/share');

Page({
  data: {
    monthKey: '',
    monthName: '',
    weekLabels: [],
    cells: [],
    selectedDate: '',
    selectedDay: '',
    todayLabel: '',
    cycleDayLabel: '',
    selectedCycleDayLabel: '',
    todayStateLabel: '',
    expectedEndText: '',
    detailLine: '',
    recordSummary: {},
    selectedDateLabel: '',
    periodStatusText: '',
    periodEndHint: '',
    canMarkPeriodEnd: false,
    isSelectedStart: false,
    isSelectedEnd: false,
    latestPeriodRange: null,
    selectedFlow: '',
    selectedPain: '',
    // 日历切月时的滑入动画类名（左/右）
    calendarAnim: '',
    // 记录页运动区：
    // sportOptions  展示区，用户在设置里勾选的运动
    // sportsDetail  当前日期已经记录过的运动列表 [{type, minutes, distance?}]
    sportOptions: [],
    sportsDetail: [],
    flowOptions: [
      { value: '少', label: '少' },
      { value: '中', label: '中' },
      { value: '多', label: '多' }
    ],
    painOptions: [
      { value: '1', label: '1' },
      { value: '2', label: '2' },
      { value: '3', label: '3' },
      { value: '4', label: '4' },
      { value: '5', label: '5' }
    ],
    currentRecordDate: '',
    records: [],
    settings: {},
    ready: false,
    // 键盘弹起时把底部弹窗整体上移的高度（px），避免输入框/保存按钮被键盘挡住
    keyboardHeight: 0,
    // 底部弹窗
    sportSheet: {
      visible: false,
      type: '',
      icon: '',
      label: '',
      needsDistance: false,
      unit: 'minute',
      unitLabel: '分钟',
      minutes: '',
      distance: '',
      editIndex: -1
    }
  },

  async onLoad() {
    this.currentMonth = new Date();
    // 即便云端拉取失败（朋友圈单页模式、首次启动尚未登录等）也要把日历渲染出来，
    // 否则页面会停留在初始空状态——cells/weekLabels/monthName 都是空，
    // 用户看到的就是「月份导航 + 图例 + 空日历网格」这种半成品。
    await this.loadMonth(this.currentMonth);
  },

  async onShow() {
    // 从设置页保存回来后，务必用最新 settings 重刷（含 sportsPreference）
    // 不再依赖 ready 标志，避免 tab 切换时错过刷新
    share.enableShareMenu();
    await this.refresh();
    // 检查姨妈提醒：只在到达提醒窗口时弹一次
    if (typeof app.checkReminder === 'function') {
      app.checkReminder();
    }
  },

  async refresh() {
    const selected = this.data.selectedDate || formatDate(new Date());
    await this.loadMonth(this.currentMonth || new Date(), selected);
  },

  async loadMonth(dateInput, selectedDateKey) {
    const monthKey = formatMonthKey(dateInput);
    const selectedDate = this.resolveSelectedDate(monthKey, selectedDateKey);
    // 先用本地缓存秒渲染，避免"没有日历"的空白闪烁；再拉云端刷新
    if (typeof app.getCachedMonthData === 'function') {
      const cached = app.getCachedMonthData(monthKey);
      if (cached && !this.data.ready) {
        const cachedModel = buildMonthModel(dateInput, cached.settings || null, cached.records || [], selectedDate);
        this.setData(this.buildPageData(cachedModel, cached.records || [], cached.settings || null, true));
      }
    }
    // 兜底渲染：即使云端调用失败，也要把日历画出来（用空数据 + 默认设置），
    // 否则朋友圈单页模式 / 未登录用户打开时会看到「空日历」。
    let data = null;
    try {
      data = await app.getMonthData(monthKey);
    } catch (error) {
      console.warn('loadMonth: getMonthData failed, render empty calendar', error);
      if (!this.data.ready) {
        const fallbackModel = buildMonthModel(dateInput, null, [], selectedDate);
        this.setData(this.buildPageData(fallbackModel, [], null, true));
      }
      return;
    }
    const model = buildMonthModel(dateInput, data.settings || null, data.records || [], selectedDate);
    this.setData(this.buildPageData(model, data.records || [], data.settings || null, true));
  },

  resolveSelectedDate(monthKey, selectedDateKey) {
    const today = formatDate(new Date());
    const candidate = selectedDateKey || this.data.selectedDate || today;
    if (candidate && candidate.startsWith(monthKey)) {
      return candidate;
    }
    if (today.startsWith(monthKey)) {
      return today;
    }
    // 选中的日期不在当前查看的月份：保留它（下方数据面板继续显示该天），
    // 本月不画选中圈——翻到别的月不该凭空圈住 1 号
    return candidate;
  },

  buildRecordSummary(record, model) {
    const summary = summarizeRecord(record);
    return {
      selectedStateLabel: model.selectedState.stateLabel,
      flowText: summary.flow,
      painText: summary.pain
    };
  },

  buildPageData(model, records, settings, ready) {
    const selectedRecord = model.selectedRecord || null;
    // 选中的日期是否在当前查看的月份内。翻月浏览时选中日期可能属于别的月：
    // 此时下方「姨妈 / 运动」卡片不跨月显示旧数据（getMonthData 只拉查看月 ±1，
    // 跨月数据时有时无反而像丢了），等用户在本月点选一天后再显示
    const isSelectedInView = Boolean(model.selectedDate) && model.selectedDate.startsWith(model.monthKey);
    const sportsDetail = isSelectedInView && Array.isArray(selectedRecord && selectedRecord.sportsDetail)
      ? selectedRecord.sportsDetail
      : [];
    const isSelectedStart = isSelectedInView && Boolean(selectedRecord && (selectedRecord.isPeriodStart || selectedRecord.periodPhase === 'start' || selectedRecord.periodPhase === '开始'));
    const isSelectedEnd = isSelectedInView && Boolean(selectedRecord && (selectedRecord.isPeriodEnd || selectedRecord.periodPhase === 'end' || selectedRecord.periodPhase === '结束'));
    // 「回到本月」按钮仅在当前查看的不是本月时才显示，本月直接隐藏避免冗余
    const showResetButton = model.monthKey !== formatMonthKey(new Date());
    // 选中的日期是未来（晚于今天）时，禁止一切记录操作（姨妈 + 运动），
    // 仅允许查看预测/预测排卵期等展示信息。未来日期不允许写入脏数据。
    const todayKey = formatDate(new Date());
    const isFutureSelected = Boolean(model.selectedDate) && model.selectedDate > todayKey;
    const futureHint = isFutureSelected
      ? `${formatLongDate(model.selectedDate)} 是未来日期，不支持标记姨妈和运动。`
      : '';
    return {
      monthKey: model.monthKey,
      monthName: model.monthName,
      weekLabels: model.weekLabels,
      cells: model.cells,
      selectedDate: model.selectedDate,
      selectedDay: String(toDate(model.selectedDate).getDate()),
      selectedDateLabel: formatLongDate(model.selectedDate),
      todayLabel: model.todayLabel,
      cycleDayLabel: model.cycleDayLabel,
      selectedCycleDayLabel: model.selectedCycleDayLabel,
      todayStateLabel: model.todayState.stateLabel,
      expectedEndText: model.expectedEndText,
      detailLine: isSelectedInView ? model.detailLine : '点选一天查看或记录',
      recordSummary: isSelectedInView
        ? this.buildRecordSummary(selectedRecord, model)
        : { selectedStateLabel: '', flowText: '', painText: '' },
      selectedFlow: isSelectedInView && selectedRecord && selectedRecord.flowLevel ? selectedRecord.flowLevel : '',
      selectedPain: isSelectedInView && selectedRecord && selectedRecord.pain !== undefined && selectedRecord.pain !== null && selectedRecord.pain !== ''
        ? String(selectedRecord.pain)
        : '',
      sportOptions: isSelectedInView ? this.buildSportOptions(settings, sportsDetail) : [],
      sportsDetail: this.decorateSportsDetail(sportsDetail),
      isSelectedInView,
      currentRecordDate: model.selectedDate,
      records,
      settings,
      selectedStateLabel: model.selectedState.stateLabel,
      latestPeriodRange: model.latestPeriodRange || null,
      periodStatusText: this.buildPeriodStatusText(model.latestPeriodRange),
      periodEndHint: this.buildPeriodEndHint(model.latestPeriodRange, model.selectedDate),
      canMarkPeriodEnd: isSelectedInView && this.canMarkPeriodEnd(model.latestPeriodRange, model.selectedDate),
      isSelectedStart,
      isSelectedEnd,
      showResetButton,
      isFutureSelected,
      futureHint,
      ready
    };
  },

  // 根据用户在设置里勾选的运动类型，生成记录页展示的图标列表
  buildSportOptions(settings, sportsDetail = []) {
    const preference = Array.isArray(settings && settings.sportsPreference)
      ? settings.sportsPreference
      : [];
    const detailMap = sportsDetail.reduce((acc, entry) => {
      if (entry && entry.type) {
        acc[entry.type] = entry;
      }
      return acc;
    }, {});
    const list = preference.length ? preference : SPORT_CATALOG.map((item) => item.type);
    return list
      .map((type) => {
        const meta = SPORT_MAP[type];
        if (!meta) {
          return null;
        }
        return {
          value: type,
          label: meta.label,
          icon: meta.icon,
          needsDistance: Boolean(meta.needsDistance),
          logged: Boolean(detailMap[type])
        };
      })
      .filter(Boolean);
  },

  // 给列表每一项算好显示字符串
  decorateSportsDetail(list = []) {
    return list.map((entry, index) => {
      const meta = SPORT_MAP[entry.type] || {};
      const parts = [`${entry.minutes} ${getSportUnitLabel(entry.type)}`];
      if (meta.needsDistance && entry.distance) {
        parts.push(`${entry.distance} 公里`);
      }
      return {
        ...entry,
        index,
        label: meta.label || entry.type,
        icon: meta.icon || '•',
        summary: parts.join(' · ')
      };
    });
  },

  buildPeriodStatusText(range) {
    if (!range) {
      return '还没有真实经期记录，可先标记开始';
    }
    if (range.open) {
      return `本次经期：${formatLongDate(range.startKey)}开始，待标记结束`;
    }
    return `最近经期：${formatLongDate(range.startKey)} - ${formatLongDate(range.endKey)}`;
  },

  buildPeriodEndHint(range, selectedDate) {
    if (!range) {
      return '先选择实际开始那天，并标记开始';
    }
    if (!range.open) {
      return '如果本次经期有误，可以重新标记开始';
    }
    if (selectedDate < range.startKey) {
      return '结束日期不能早于开始日期';
    }
    if (selectedDate > formatDate(new Date())) {
      return '不能把未来日期标记为结束';
    }
    return `可把 ${formatLongDate(selectedDate)} 标记为结束`;
  },

  canMarkPeriodEnd(range, selectedDate) {
    const today = formatDate(new Date());
    return Boolean(range && range.open && selectedDate >= range.startKey && selectedDate <= today);
  },

  async selectDay(event) {
    const dateKey = event.currentTarget.dataset.date;
    const inMonth = event.currentTarget.dataset.inMonth === 'true' || event.currentTarget.dataset.inMonth === true;
    if (!inMonth) {
      return;
    }
    const monthKey = dateKey.slice(0, 7);
    const data = await app.getMonthData(monthKey);
    const model = buildMonthModel(dateKey, data.settings, data.records, dateKey);
    this.currentMonth = new Date(`${monthKey}-01T00:00:00`);
    this.setData(this.buildPageData(model, data.records, data.settings, true));
  },

  async prevMonth() {
    await this.swipeToMonth(-1);
  },

  async nextMonth() {
    await this.swipeToMonth(1);
  },

  // 记录手指按下的起点，用于在 touchend 时判断是否为左右滑动
  onCalendarTouchStart(event) {
    const touch = (event.touches && event.touches[0]) || (event.changedTouches && event.changedTouches[0]);
    this._swipeStart = touch ? { x: touch.clientX, y: touch.clientY, t: Date.now() } : null;
  },

  // 判定为水平滑动后切月：左滑看下一月，右滑看上一月
  onCalendarTouchEnd(event) {
    const start = this._swipeStart;
    this._swipeStart = null;
    if (!start) {
      return;
    }
    const touch = (event.changedTouches && event.changedTouches[0]) || (event.touches && event.touches[0]);
    if (!touch) {
      return;
    }
    const dx = touch.clientX - start.x;
    const dy = touch.clientY - start.y;
    const elapsed = Date.now() - start.t;
    // 阈值：水平位移足够大、且明显比垂直位移大（避免和纵向滚动冲突），并在合理时间内完成
    const MIN_DISTANCE = 50;
    if (elapsed > 800 || Math.abs(dx) < MIN_DISTANCE || Math.abs(dx) < Math.abs(dy) * 1.5) {
      return;
    }
    if (dx < 0) {
      this.swipeToMonth(1);
    } else {
      this.swipeToMonth(-1);
    }
  },

  async swipeToMonth(delta) {
    // 左滑(delta=1)：新月从右侧滑入；右滑(delta=-1)：新月从左侧滑入
    this.setData({ calendarAnim: delta > 0 ? 'anim-in-left' : 'anim-in-right' });
    this.currentMonth = addMonths(this.currentMonth || new Date(), delta);
    await this.loadMonth(this.currentMonth, this.data.selectedDate);
    // 动画播放后清除类名，便于下次重新触发
    setTimeout(() => this.setData({ calendarAnim: '' }), 280);
  },

  async resetToCurrent() {
    this.currentMonth = new Date();
    const today = formatDate(new Date());
    await this.loadMonth(this.currentMonth, today);
  },

  createToday() {
    wx.navigateTo({
      url: `/pages/editor/index?date=${this.data.selectedDate || formatDate(new Date())}&type=note`
    });
  },

  openEditor(event) {
    const type = event.currentTarget.dataset.type;
    wx.navigateTo({
      url: `/pages/editor/index?date=${this.data.selectedDate || formatDate(new Date())}&type=${type}`
    });
  },

  setPeriodYes(event) {
    const value = event.currentTarget.dataset.value;
    if (value === 'yes') {
      wx.navigateTo({
        url: `/pages/editor/index?date=${this.data.selectedDate || formatDate(new Date())}&type=period`
      });
    }
  },

  openInsights() {
    wx.reLaunch({
      url: '/pages/insights/index'
    });
  },

  // 任何写入（姨妈 / 流量 / 痛感 / 运动）前都先过这一道：未来日期一律拒绝
  // 防御层即便 WXML 已 wx:if 隐藏（卡片整体不渲染），也要再保险一次，
  // 避免日历滑动过程中、调试器手动触发等边缘情况绕过 UI 拦截写入脏数据
  assertNotFuture(date) {
    if (date && date > formatDate(new Date())) {
      wx.showToast({
        title: '未来日期不允许标记',
        icon: 'none'
      });
      return false;
    }
    return true;
  },

  async saveSelectedRecord(patch) {
    const date = this.data.selectedDate || formatDate(new Date());
    await app.saveRecord({
      date,
      ...patch
    });
    await this.loadMonth(this.currentMonth || new Date(), date);
  },

  async markPeriodStart() {
    const date = this.data.selectedDate || formatDate(new Date());
    if (date > formatDate(new Date())) {
      wx.showToast({
        title: '不能标记未来',
        icon: 'none'
      });
      return;
    }
    const latestRange = this.data.latestPeriodRange;
    if (latestRange && latestRange.open) {
      wx.showModal({
        title: '上次经期还未结束',
        content: `${formatLongDate(latestRange.startKey)}的经期还没标记结束，请先在该次经期内选一天，点"标记结束"。`,
        showCancel: false,
        confirmText: '好的'
      });
      return;
    }

    await app.saveRecord({
      date,
      periodPhase: 'start',
      isPeriod: true,
      isPeriodStart: true,
      isPeriodEnd: false
    });
    wx.showToast({
      title: '已标记开始',
      icon: 'success'
    });
    await this.loadMonth(this.currentMonth || new Date(), date);
  },

  async markPeriodEnd() {
    const date = this.data.selectedDate || formatDate(new Date());
    if (!this.assertNotFuture(date)) {
      return;
    }
    const range = this.data.latestPeriodRange;
    if (!this.canMarkPeriodEnd(range, date)) {
      wx.showToast({
        title: '不能标记结束',
        icon: 'none'
      });
      return;
    }

    await app.saveRecord({
      date,
      periodPhase: 'end',
      isPeriod: true,
      isPeriodStart: date === range.startKey,
      isPeriodEnd: true
    });
    wx.showToast({
      title: '已标记结束',
      icon: 'success'
    });
    await this.loadMonth(this.currentMonth || new Date(), date);
  },

  async clearPeriodStart() {
    const date = this.data.selectedDate || formatDate(new Date());
    if (!this.assertNotFuture(date)) {
      return;
    }
    const confirmed = await new Promise((resolve) => {
      wx.showModal({
        title: '取消标记开始',
        content: `确定取消 ${formatLongDate(date)} 的经期开始标记吗？该天将不再是本次经期的起点。`,
        confirmText: '取消标记',
        cancelText: '再想想',
        success: (res) => resolve(Boolean(res.confirm))
      });
    });
    if (!confirmed) {
      return;
    }
    await app.saveRecord({
      date,
      periodPhase: '',
      isPeriod: false,
      isPeriodStart: false,
      isPeriodEnd: false
    });
    wx.showToast({
      title: '已取消开始',
      icon: 'success'
    });
    await this.loadMonth(this.currentMonth || new Date(), date);
  },

  async clearPeriodEnd() {
    const date = this.data.selectedDate || formatDate(new Date());
    if (!this.assertNotFuture(date)) {
      return;
    }
    const confirmed = await new Promise((resolve) => {
      wx.showModal({
        title: '取消标记结束',
        content: `确定取消 ${formatLongDate(date)} 的经期结束标记吗？本次经期会恢复为进行中。`,
        confirmText: '取消标记',
        cancelText: '再想想',
        success: (res) => resolve(Boolean(res.confirm))
      });
    });
    if (!confirmed) {
      return;
    }
    const isStartToo = Boolean(this.data.isSelectedStart);
    await app.saveRecord({
      date,
      periodPhase: isStartToo ? 'start' : '',
      isPeriod: isStartToo,
      isPeriodStart: isStartToo,
      isPeriodEnd: false
    });
    wx.showToast({
      title: '已取消结束',
      icon: 'success'
    });
    await this.loadMonth(this.currentMonth || new Date(), date);
  },

  async selectFlow(event) {
    const date = this.data.selectedDate || formatDate(new Date());
    if (!this.assertNotFuture(date)) {
      return;
    }
    const value = event.currentTarget.dataset.value;
    // 再次点击已选中的流量 → 取消标记
    const flowLevel = this.data.selectedFlow === value ? '' : value;
    this.setData({ selectedFlow: flowLevel });
    await this.saveSelectedRecord({ flowLevel });
  },

  async selectPain(event) {
    const date = this.data.selectedDate || formatDate(new Date());
    if (!this.assertNotFuture(date)) {
      return;
    }
    const value = event.currentTarget.dataset.value;
    // 再次点击已选中的痛感 → 取消标记
    const pain = this.data.selectedPain === value ? '' : value;
    this.setData({ selectedPain: pain });
    await this.saveSelectedRecord({ pain });
  },

  // 点图标 → 打开底部弹窗；如果这个类型今天已经有记录，进入编辑模式
  openSportSheet(event) {
    const date = this.data.selectedDate || formatDate(new Date());
    if (!this.assertNotFuture(date)) {
      return;
    }
    const type = event.currentTarget.dataset.value;
    const meta = SPORT_MAP[type];
    if (!meta) {
      return;
    }
    const existingIndex = this.data.sportsDetail.findIndex((entry) => entry.type === type);
    const existing = existingIndex > -1 ? this.data.sportsDetail[existingIndex] : null;
    this.setData({
      sportSheet: {
        visible: true,
        type,
        icon: meta.icon,
        label: meta.label,
        needsDistance: Boolean(meta.needsDistance),
        unit: getSportUnit(type),
        unitLabel: getSportUnitLabel(type),
        minutes: existing ? String(existing.minutes) : '',
        distance: existing && existing.distance ? String(existing.distance) : '',
        editIndex: existingIndex
      }
    });
  },

  // 点已记录项 → 直接进入该条编辑
  editSportEntry(event) {
    const date = this.data.selectedDate || formatDate(new Date());
    if (!this.assertNotFuture(date)) {
      return;
    }
    const index = Number(event.currentTarget.dataset.index);
    const entry = this.data.sportsDetail[index];
    if (!entry) {
      return;
    }
    const meta = SPORT_MAP[entry.type];
    if (!meta) {
      return;
    }
    this.setData({
      sportSheet: {
        visible: true,
        type: entry.type,
        icon: meta.icon,
        label: meta.label,
        needsDistance: Boolean(meta.needsDistance),
        unit: getSportUnit(entry.type),
        unitLabel: getSportUnitLabel(entry.type),
        minutes: String(entry.minutes),
        distance: entry.distance ? String(entry.distance) : '',
        editIndex: index
      }
    });
  },

  closeSportSheet() {
    this.setData({ 'sportSheet.visible': false, keyboardHeight: 0 });
  },

  onSportMinutesInput(event) {
    this.setData({ 'sportSheet.minutes': event.detail.value });
  },

  onSportDistanceInput(event) {
    this.setData({ 'sportSheet.distance': event.detail.value });
  },

  // 键盘高度变化：把底部弹窗整体上移键盘高度，避免输入框/保存按钮被挡
  onSheetKeyboardHeightChange(event) {
    const height = (event.detail && event.detail.height) || 0;
    this.setData({ keyboardHeight: height });
  },

  async confirmSportSheet() {
    const sheet = this.data.sportSheet;
    const date = this.data.selectedDate || formatDate(new Date());
    if (!this.assertNotFuture(date)) {
      this.closeSportSheet();
      return;
    }
    const minutes = Number(sheet.minutes);
    if (!minutes || minutes <= 0) {
      wx.showToast({ title: `请填写${sheet.unitLabel === '天' ? '天数' : '时长（分钟）'}`, icon: 'none' });
      return;
    }
    if (sheet.needsDistance) {
      const distance = Number(sheet.distance);
      if (!distance || distance <= 0) {
        wx.showToast({ title: '请填写公里数', icon: 'none' });
        return;
      }
    }
    // rebuild sportsDetail (from raw record, not the decorated one)
    const raw = (this.data.sportsDetail || []).map((entry) => ({
      type: entry.type,
      minutes: entry.minutes,
      ...(entry.distance ? { distance: entry.distance } : {})
    }));
    const nextEntry = { type: sheet.type, minutes };
    if (sheet.needsDistance) {
      nextEntry.distance = Number(sheet.distance);
    }
    if (sheet.editIndex > -1) {
      raw[sheet.editIndex] = nextEntry;
    } else {
      // 同类型如果已存在（防御），替换而不是追加
      const existingIdx = raw.findIndex((entry) => entry.type === sheet.type);
      if (existingIdx > -1) {
        raw[existingIdx] = nextEntry;
      } else {
        raw.push(nextEntry);
      }
    }
    // 先立刻收起弹窗并提示（乐观更新），不等云函数往返，避免"点了保存半天才收起"
    this.setData({
      'sportSheet.visible': false,
      keyboardHeight: 0,
      sportsDetail: this.decorateSportsDetail(raw)
    });
    wx.showToast({ title: '已记录', icon: 'success' });
    // 后台落库 + 刷新月数据；失败给出提示
    try {
      await this.saveSelectedRecord({ sportsDetail: raw });
    } catch (error) {
      wx.showToast({ title: '保存失败，请重试', icon: 'none' });
    }
  },

  async removeSportSheet() {
    const sheet = this.data.sportSheet;
    const date = this.data.selectedDate || formatDate(new Date());
    if (!this.assertNotFuture(date)) {
      this.closeSportSheet();
      return;
    }
    if (sheet.editIndex < 0) {
      this.closeSportSheet();
      return;
    }
    const confirmed = await new Promise((resolve) => {
      wx.showModal({
        title: '删除这条运动记录',
        content: `确定删除 ${sheet.label} 吗？`,
        confirmText: '删除',
        cancelText: '再想想',
        success: (res) => resolve(Boolean(res.confirm))
      });
    });
    if (!confirmed) {
      return;
    }
    const raw = (this.data.sportsDetail || [])
      .filter((_, idx) => idx !== sheet.editIndex)
      .map((entry) => ({
        type: entry.type,
        minutes: entry.minutes,
        ...(entry.distance ? { distance: entry.distance } : {})
      }));
    // 同样乐观更新：先收弹窗、提示，再后台落库
    this.setData({
      'sportSheet.visible': false,
      keyboardHeight: 0,
      sportsDetail: this.decorateSportsDetail(raw)
    });
    wx.showToast({ title: '已删除', icon: 'success' });
    try {
      await this.saveSelectedRecord({ sportsDetail: raw });
    } catch (error) {
      wx.showToast({ title: '删除失败，请重试', icon: 'none' });
    }
  },

  noop() {},

  // 分享给好友（右上角菜单「转发」或 <button open-type="share">）
  onShareAppMessage() {
    return share.getShareMessage();
  },

  // 分享到朋友圈（右上角菜单「分享到朋友圈」）
  onShareTimeline() {
    return share.getShareMessage();
  }
});
