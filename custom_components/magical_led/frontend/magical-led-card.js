const CARD_TAG = "magical-led-card";

class MagicalLedCard extends HTMLElement {
  static getStubConfig() { return { entity: "" }; }
  static getConfigElement() { return document.createElement("magical-led-card-editor"); }

  setConfig(config) {
    if (!config) throw new Error("Invalid configuration");
    this._config = { ...config };
    this._render();
  }

  set hass(hass) {
    const old = this._hass;
    this._hass = hass;
    if (!this._initialized && hass) {
      this._initialized = true;
      this._init();
    } else if (old && this._config?.entity && old.states[this._config.entity] !== hass.states[this._config.entity]) {
      this._render();
    }
  }

  getCardSize() { return 6; }

  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._hass = null;
    this._config = null;
    this._entry = null;
    this._info = null;
    this._animations = {};
    // wireSpeed is UI value: 1=slowest, 10=fastest. Buffered only.
    this._state = { name: "", width: 20, height: 26, frames: [], frameIndex: 0, color: "#ff0000", brush: "paint", fps: 1, wireSpeed: 1, status: "" };
    this._painting = false;
    this._previewTimer = null;
  }

  disconnectedCallback() {
    this._stopPreview(false);
  }

  _stopPreview(render = true) {
    if (this._previewTimer) {
      clearInterval(this._previewTimer);
      this._previewTimer = null;
      if (render) this._render();
    }
  }

  _togglePreview() {
    if (this._previewTimer) {
      this._stopPreview(true);
      return;
    }
    if (this._state.frames.length <= 1) {
      this._state.status = "Add at least 2 frames to preview animation";
      this._render();
      return;
    }
    const fps = Math.max(0.1, Math.min(30, Number(this._state.fps) || 1));
    this._previewTimer = setInterval(() => {
      this._state.frameIndex = (this._state.frameIndex + 1) % this._state.frames.length;
      this._render();
    }, Math.round(1000 / fps));
    this._render();
  }

  _imageDataToFrame(imgData, w, h) {
    const out = [];
    const d = imgData.data;
    for (let y = 0; y < h; y++) {
      const row = [];
      for (let x = 0; x < w; x++) {
        const idx = (y * w + x) * 4;
        row.push([d[idx], d[idx + 1], d[idx + 2]]);
      }
      out.push(row);
    }
    return out;
  }

  async _importImage(file) {
    if (!file) return;
    this._stopPreview(false);
    const w = this._state.width, h = this._state.height;
    const canvas = document.createElement("canvas");
    canvas.width = w;
    canvas.height = h;
    const ctx = canvas.getContext("2d", { willReadFrequently: true });
    ctx.imageSmoothingEnabled = false;
    try {
      const frames = [];
      if (typeof ImageDecoder !== "undefined" && file.type) {
        try {
          const supported = await ImageDecoder.isTypeSupported(file.type);
          if (supported) {
            const buf = await file.arrayBuffer();
            const decoder = new ImageDecoder({ data: buf, type: file.type });
            await decoder.tracks.ready;
            const count = Math.min(decoder.tracks.selectedTrack?.frameCount || 1, 64);
            for (let i = 0; i < count; i++) {
              const { image } = await decoder.decode({ frameIndex: i });
              ctx.clearRect(0, 0, w, h);
              ctx.drawImage(image, 0, 0, w, h);
              image.close();
              frames.push(this._imageDataToFrame(ctx.getImageData(0, 0, w, h), w, h));
            }
            decoder.close();
          }
        } catch (_) { /* fall back to createImageBitmap */ }
      }
      if (!frames.length) {
        const bitmap = await createImageBitmap(file);
        ctx.clearRect(0, 0, w, h);
        ctx.drawImage(bitmap, 0, 0, w, h);
        bitmap.close?.();
        frames.push(this._imageDataToFrame(ctx.getImageData(0, 0, w, h), w, h));
      }
      this._state.frames = frames;
      this._state.frameIndex = 0;
      this._state.status = `Imported ${frames.length} frame(s) from ${file.name}`;
    } catch (e) {
      this._state.status = `Import error: ${e.message || e}`;
    }
    this._render();
  }

  async _send(type, data = {}) { return this._hass.callWS({ type, ...data }); }

  async _init() {
    await this._resolveEntry();
    this._render();
  }

  async _resolveEntry() {
    try {
      const cfg = await this._send("magical_led/config");
      let configEntryId = null;
      if (this._config?.entity) {
        try {
          const entReg = await this._send("config/entity_registry/get", { entity_id: this._config.entity });
          configEntryId = entReg?.config_entry_id || null;
        } catch (_) { /* entity may be orphaned; fall back to first entry */ }
      }
      this._entry = (configEntryId && cfg.entries.find((e) => e.entry_id === configEntryId)) || cfg.entries[0];
      if (this._entry) {
        this._info = await this._send("magical_led/device_info", { entry_id: this._entry.entry_id });
        if (!this._config?.entity && this._info?.entity_id) {
          this._config = { ...(this._config || {}), entity: this._info.entity_id };
        }
        this._animations = await this._send("magical_led/animations/list", { entry_id: this._entry.entry_id });
        const w = this._info?.width || 20, h = this._info?.height || 26;
        if (!this._state.frames.length) { this._state.width = w; this._state.height = h; this._state.frames = [this._emptyFrame(w, h)]; }
      }
    } catch (e) { this._state.status = `Error: ${e.message || e}`; }
    this._render();
  }

  _esc(s) {
    return String(s ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  _emptyFrame(w, h, fill = [0,0,0]) { return Array.from({ length: h }, () => Array.from({ length: w }, () => [...fill])); }
  _hexToRgb(hex) { const m=/^#?([a-f\d]{2})([a-f\d]{2})([a-f\d]{2})$/i.exec(hex); return m?[parseInt(m[1],16),parseInt(m[2],16),parseInt(m[3],16)]:[255,0,0]; }
  _rgbToHex(rgb) { return "#" + rgb.map((c)=>Number(c).toString(16).padStart(2,"0")).join(""); }
  _currentFrame() { return this._state.frames[this._state.frameIndex]; }

  _setPixel(x,y) {
    const f=this._currentFrame(); if(!f?.[y]?.[x]) return;
    f[y][x]=this._state.brush==="erase"?[0,0,0]:this._hexToRgb(this._state.color);
    const cell=this.shadowRoot.querySelector(`.cell[data-x="${x}"][data-y="${y}"]`);
    if(cell) cell.style.background=this._rgbToHex(f[y][x]);
  }

  _addFrame(copy=false) {
    const w=this._state.width,h=this._state.height;
    const f=copy?JSON.parse(JSON.stringify(this._currentFrame())):this._emptyFrame(w,h);
    this._state.frames.splice(this._state.frameIndex+1,0,f); this._state.frameIndex++; this._render();
  }
  _deleteFrame() { if(this._state.frames.length<=1) return; this._state.frames.splice(this._state.frameIndex,1); this._state.frameIndex=Math.max(0,this._state.frameIndex-1); this._render(); }
  _fillFrame() { const rgb=this._state.brush==="erase"?[0,0,0]:this._hexToRgb(this._state.color); const f=this._currentFrame(); for(let y=0;y<f.length;y++) for(let x=0;x<f[y].length;x++) f[y][x]=[...rgb]; this._render(); }

  async _save() {
    if (!this._entry || !this._state.name.trim()) { this._state.status="Name required"; this._render(); return; }
    try {
      const uiWs = Math.max(1, Math.min(10, Number(this._state.wireSpeed) || 1));
      const wire_speed = 11 - uiWs; // store as device value
      await this._send("magical_led/animations/save", { entry_id: this._entry.entry_id, animation_name: this._state.name.trim(), frames: this._state.frames, fps: Number(this._state.fps), wire_speed });
      this._state.status="Saved"; await this._resolveEntry();
    } catch(e){ this._state.status=`Save error: ${e.message||e}`; this._render(); }
  }
  async _load(name) { const a=this._animations[name]; if(!a) return; this._state.name=name; this._state.frames=JSON.parse(JSON.stringify(a.frames)); this._state.frameIndex=0; this._state.fps=a.fps||1; // Stored wire_speed is device value (1=fast..10=slow); convert to UI (1=slow..10=fast).
    const devWs = Number(a.wire_speed ?? 10); this._state.wireSpeed = 11 - Math.max(1, Math.min(10, devWs));
    this._state.height=this._state.frames[0]?.length||this._state.height; this._state.width=this._state.frames[0]?.[0]?.length||this._state.width; this._state.status=`Loaded ${name}`; this._render(); }
  async _delete(name) { if(!this._entry||!confirm(`Delete ${name}?`)) return; await this._send("magical_led/animations/delete",{entry_id:this._entry.entry_id,animation_name:name}); await this._resolveEntry(); }

  async _play(service) {
    if (!this._config?.entity) return;
    if (service === "store_animation" && !confirm("Overwrite the controller's persistent custom animation slot?")) return;
    this._stopPreview(false);
    this._state.status=`Running ${service}...`; this._render();
    try {
      const data = { entity_id: this._config.entity, frames: this._state.frames };
      if (service === "play_frames") { data.fps = Math.max(0.1, Number(this._state.fps) || 0.1); data.repeat = null; }
      else if (service === "play_animation" || service === "store_animation") {
        const uiWs=Math.max(1,Math.min(10,Number(this._state.wireSpeed)||1));
        data.wire_speed = 11-uiWs;
        if (service === "store_animation") data.overwrite = true;
      }
      await this._hass.callService("magical_led", service, data);
      this._state.status=`${service} sent (${service==="play_frames"?`fps=${data.fps}`:`wire_speed=${data.wire_speed} device`})`;
    } catch(e){ this._state.status=`Error: ${e.message||e}`; }
    this._render();
  }

  _render() {
    if (!this._config) return;
    const f = this._currentFrame() || this._emptyFrame(this._state.width,this._state.height);
    const names = Object.keys(this._animations||{});
    this.shadowRoot.innerHTML = `
      <style>
        :host{display:block}
        ha-card{padding:16px}
        .row{display:flex;gap:8px;flex-wrap:wrap;align-items:end;margin-bottom:10px}
        label{display:flex;flex-direction:column;font-size:12px;gap:4px}
        input,select,button{font:inherit;padding:6px 8px;border-radius:8px;border:1px solid var(--divider-color);background:var(--card-background-color);color:var(--primary-text-color)}
        button{cursor:pointer;background:var(--primary-color);color:var(--text-primary-color,#fff);border:none}
        button.secondary{background:var(--secondary-background-color);color:var(--primary-text-color);border:1px solid var(--divider-color)}
        button.danger{background:var(--error-color,#db4437)}
        .grid{display:grid;gap:1px;background:var(--divider-color);width:max-content;max-width:100%;overflow:auto;border:1px solid var(--divider-color);user-select:none;touch-action:none}
        .cell{width:16px;height:16px;min-width:16px;cursor:pointer}
        .frames{display:flex;gap:6px;flex-wrap:wrap;margin:8px 0}
        .frame-btn.active{outline:2px solid var(--primary-color)}
        .status{font-size:12px;opacity:.85;white-space:pre-wrap;margin-top:8px}
        .muted{opacity:.7;font-size:12px}
      </style>
      <ha-card>
        <div style="font-size:18px;font-weight:500;margin-bottom:4px">Magical LED Animation Editor</div>
        <div class="muted">Custom card. ${this._esc(this._config.entity)}${this._info?` - ${this._info.width}x${this._info.height}`:""}</div>
        <div class="row" style="margin-top:10px">
          <label>Name<input id="name" value="${this._esc(this._state.name)}" placeholder="my-animation"></label>
          <label>FPS (live, play_frames)<input id="fps" type="number" min="0.1" max="30" step="0.1" value="${this._esc(this._state.fps)}"></label>
          <label>Wire speed (buffered, 1=slow 10=fast)<input id="ws" type="number" min="1" max="10" step="1" value="${this._esc(this._state.wireSpeed)}"></label>
          <button id="save">Save</button>
          <button id="preview" class="secondary">${this._previewTimer ? "Stop preview" : "Preview"}</button>
          <button id="playFrames" class="secondary">Play live</button>
          <button id="playAnim" class="secondary">Play buffered</button>
          <button id="storeAnim" class="danger">Store persistently</button>
          <label class="secondary" style="display:inline-flex;align-items:center;cursor:pointer;padding:6px 8px;border-radius:8px;border:1px solid var(--divider-color)">Import PNG/GIF<input id="importFile" type="file" accept="image/*" style="display:none"></label>
        </div>
        <div class="muted" style="margin-bottom:10px">Live uses FPS and sends pixels over BLE one-by-one; it cannot be atomically latched, so large grids may show build-up and FPS below throughput is best-effort. Buffered uploads frames and controller plays them atomically by wire speed (1=fastest, 10=slowest on device; UI shows 1=slow 10=fast).</div>
        <div class="row">
          <label>Color<input id="color" type="color" value="${this._esc(this._state.color)}"></label>
          <label>Tool<select id="brush"><option value="paint" ${this._state.brush==="paint"?"selected":""}>Paint</option><option value="erase" ${this._state.brush==="erase"?"selected":""}>Erase</option></select></label>
          <button id="fill" class="secondary">Fill</button>
          <button id="addFrame" class="secondary">Add frame</button>
          <button id="dupFrame" class="secondary">Duplicate</button>
          <button id="delFrame" class="danger">Delete frame</button>
        </div>
        <div class="frames">${this._state.frames.map((_,i)=>`<button class="secondary frame-btn ${i===this._state.frameIndex?"active":""}" data-frame="${i}">Frame ${i+1}</button>`).join("")}</div>
        <div class="grid" id="grid" style="grid-template-columns:repeat(${this._state.width}, 16px);">
          ${f.map((row,y)=>row.map((rgb,x)=>`<div class="cell" data-x="${x}" data-y="${y}" style="background:${this._rgbToHex(rgb)}"></div>`).join("")).join("")}
        </div>
        <div class="status">${this._esc(this._state.status||"")}</div>
        <div style="margin-top:12px;font-weight:500">Saved animations</div>
        <div class="frames">${names.length?names.map((n)=>`<span style="display:inline-flex;gap:4px;align-items:center"><button class="secondary" data-load="${this._esc(n)}">${this._esc(n)}</button><button class="danger" data-del="${this._esc(n)}">x</button></span>`).join(""):'<span class="muted">None</span>'}</div>
      </ha-card>`;
    this._bind();
  }

  _bind() {
    const $ = (id)=>this.shadowRoot.getElementById(id);
    $("name")?.addEventListener("input",e=>this._state.name=e.target.value);
    $("fps")?.addEventListener("input",e=>this._state.fps=e.target.value);
    $("ws")?.addEventListener("input",e=>this._state.wireSpeed=e.target.value);
    $("color")?.addEventListener("input",e=>this._state.color=e.target.value);
    $("brush")?.addEventListener("change",e=>this._state.brush=e.target.value);
    $("save")?.addEventListener("click",()=>this._save());
    $("preview")?.addEventListener("click",()=>this._togglePreview());
    $("fill")?.addEventListener("click",()=>this._fillFrame());
    $("addFrame")?.addEventListener("click",()=>this._addFrame(false));
    $("dupFrame")?.addEventListener("click",()=>this._addFrame(true));
    $("delFrame")?.addEventListener("click",()=>this._deleteFrame());
    $("playFrames")?.addEventListener("click",()=>this._play("play_frames"));
    $("playAnim")?.addEventListener("click",()=>this._play("play_animation"));
    $("storeAnim")?.addEventListener("click",()=>this._play("store_animation"));
    $("importFile")?.addEventListener("change",(e)=>{ const f=e.target.files?.[0]; if(f) this._importImage(f); e.target.value=""; });
    this.shadowRoot.querySelectorAll("[data-frame]").forEach((b)=>b.addEventListener("click",()=>{this._state.frameIndex=Number(b.dataset.frame); this._render();}));
    this.shadowRoot.querySelectorAll("[data-load]").forEach((b)=>b.addEventListener("click",()=>this._load(b.dataset.load)));
    this.shadowRoot.querySelectorAll("[data-del]").forEach((b)=>b.addEventListener("click",()=>this._delete(b.dataset.del)));
    const grid=$("grid");
    grid?.addEventListener("pointerdown",(ev)=>{this._painting=true; grid.setPointerCapture?.(ev.pointerId); this._paintEvent(ev);});
    grid?.addEventListener("pointermove",(ev)=>{if(this._painting) this._paintEvent(ev);});
    grid?.addEventListener("pointerup",()=>{this._painting=false;});
    grid?.addEventListener("pointerleave",()=>{this._painting=false;});
  }
  _paintEvent(ev){ const cell=ev.composedPath().find((n)=>n.dataset&&n.dataset.x!==undefined); if(cell) this._setPixel(Number(cell.dataset.x),Number(cell.dataset.y)); }
}

class MagicalLedCardEditor extends HTMLElement {
  setConfig(config){ this._config=config; this._render(); }
  set hass(hass){ this._hass=hass; this._render(); }
  _esc(s){ return String(s??"").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;"); }
  _render(){
    if(!this._hass||!this._config) return;
    const entities = Object.keys(this._hass.states).filter((e)=>e.startsWith("light."));
    if(!this._config.entity && entities.length) {
      this._config = {...this._config, entity: entities[0]};
      this.dispatchEvent(new CustomEvent("config-changed",{detail:{config:this._config}, bubbles:true, composed:true}));
    }
    this.innerHTML = `<div style="padding:8px"><label>Entity<select id="entity">${entities.map((e)=>`<option value="${this._esc(e)}" ${e===this._config.entity?"selected":""}>${this._esc(e)}</option>`).join("")}</select></label></div>`;
    this.querySelector("#entity")?.addEventListener("change",(e)=>{ this._config={...this._config, entity:e.target.value}; this.dispatchEvent(new CustomEvent("config-changed",{detail:{config:this._config}, bubbles:true, composed:true})); });
  }
}

if (!customElements.get(CARD_TAG)) {
  customElements.define(CARD_TAG, MagicalLedCard);
}
if (!customElements.get("magical-led-card-editor")) {
  customElements.define("magical-led-card-editor", MagicalLedCardEditor);
}
window.customCards = window.customCards || [];
if (!window.customCards.some((c) => c.type === CARD_TAG)) {
  window.customCards.push({ type: CARD_TAG, name: "Magical LED Animation Card", description: "Graphical 2D frame/animation editor for Magical LED", preview: true });
}
