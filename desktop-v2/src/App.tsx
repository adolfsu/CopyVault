import Updates from "./Updates";
import { BookOpen, ClipboardCheck, Settings, PanelLeft, Search, Copy, Plus, RefreshCw, Upload, Download, List, LayoutGrid, ListChecks, X } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import "./App.css";

type Page = "library" | "review" | "settings";
type TagGroup = "category" | "angle" | "carrier" | "evidence" | "risk";
type TagRecord = { tag_id: string; tag_group: TagGroup; name: string; usage_count: number };
type Product = { product_id: string; name: string; primary_category?: string; primary_category_tag_id?: string; is_active: number; claim_count: number };
type TagSuggestion = { action: "rename" | "merge" | "delete"; tag_id: string; name?: string; target_id?: string };
type Claim = {
  claim_id: string;
  updated_at: string;
  text: string;
  sentence_type?: string | null;
  risk_level: string;
  review_status: string;
  tags: Partial<Record<TagGroup, string[]>>;
  products: Array<{ product_id: string; name: string }>;
};
type LibraryResult = { items: Claim[]; total: number; pending: number };
type GroupValues = Record<TagGroup, string[]>;

const tagGroups: Array<{ key: TagGroup; label: string }> = [
  { key: "category", label: "类目" },
  { key: "angle", label: "表达角度" },
  { key: "carrier", label: "载体" },
  { key: "evidence", label: "证据" },
  { key: "risk", label: "风险" },
];

const emptyGroups = (): GroupValues => ({ category: [], angle: [], carrier: [], evidence: [], risk: [] });
const initialMessage = "正在连接本地文案库…";

const sentenceTypes = ["数字型", "否定型", "疑问型", "命令型", "结果承诺型", "其他", "unknown"];

function readPreference(key: string) {
  try {
    return window.localStorage.getItem(key) ?? "";
  } catch {
    return "";
  }
}

async function copyText(text: string) {
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    const temporary = document.createElement("textarea");
    temporary.value = text;
    temporary.style.position = "fixed";
    temporary.style.opacity = "0";
    document.body.append(temporary);
    temporary.select();
    const copied = document.execCommand("copy");
    temporary.remove();
    if (!copied) throw new Error("系统剪贴板暂不可用");
  }
}

function Tag({ children, tone = "neutral" }: { children: string; tone?: string }) {
  return <span className={"tag " + tone}>{children}</span>;
}

function ChoiceMenu({ label, options, selected, toggle }: {
  label: string;
  options: Array<{ id: string; name: string }>;
  selected: string[];
  toggle: (id: string) => void;
}) {
  const [search, setSearch] = useState("");
  const matches = options.filter(item => item.name.toLowerCase().includes(search.trim().toLowerCase()));
  return <details className="filter-group" name="filters" onToggle={event => {
    const menu = event.currentTarget;
    if (!menu.open) return setSearch("");
    const panel = menu.querySelector<HTMLElement>(".filter-options")!;
    panel.style.left = Math.min(0, innerWidth - menu.getBoundingClientRect().left - panel.offsetWidth - 24) + "px";
    panel.querySelector("input")?.focus();
  }}>
    <summary>{label}{selected.length > 0 && <b>{selected.length}</b>}</summary>
    <div className="filter-options">
      <input aria-label={"搜索" + label} placeholder={"搜索" + label} value={search} onChange={e => setSearch(e.target.value)} />
      {matches.map(item => <button key={item.id} className="filter-chip" aria-pressed={selected.includes(item.id)} onClick={() => toggle(item.id)}>{item.name}</button>)}
      {!matches.length && <span>没有匹配项</span>}
    </div>
  </details>;
}

type CategoryAction = "新增" | "改名" | "合并" | "删除";

function CategoryDirectory({ categories, products, busy, refresh, notify, updateFilter }: {
  categories: TagRecord[];
  products: Product[];
  busy: boolean;
  refresh: () => Promise<void>;
  notify: (message: string) => void;
  updateFilter: (previous: string, next: string) => void;
}) {
  const [query, setQuery] = useState("");
  const [scope, setScope] = useState("");
  const [source, setSource] = useState<TagRecord>();
  const [action, setAction] = useState<CategoryAction>("新增");
  const [value, setValue] = useState("");
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  const counts = useMemo(() => {
    const totals = new Map<string, number>();
    for (const product of products) {
      const id = product.primary_category_tag_id;
      if (id) totals.set(id, (totals.get(id) ?? 0) + 1);
    }
    return totals;
  }, [products]);
  const matches = categories.filter(tag => {
    if (!tag.name.toLowerCase().includes(query.trim().toLowerCase())) return false;
    const used = counts.has(tag.tag_id) || tag.usage_count > 0;
    return !scope || (scope === "used" ? used : !used);
  });
  const target = categories.find(tag => tag.tag_id === value);
  const editing = action === "新增" || action === "改名";

  function open(next: CategoryAction, tag?: TagRecord) {
    setAction(next);
    setSource(tag);
    setValue(next === "改名" ? tag?.name ?? "" : "");
    setError("");
    dialog.current?.showModal();
  }

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (saving) return;
    setSaving(true);
    try {
      const name = value.trim();
      if (!source) {
        await invoke("create_category", { name });
        setQuery("");
        setScope("");
      } else if (action === "改名") {
        await invoke("rename_tag", { tagId: source.tag_id, name });
        updateFilter(source.name, name);
      } else if (action === "合并" && target) {
        await invoke("merge_tags", { sourceId: source.tag_id, targetId: target.tag_id });
        updateFilter(source.name, target.name);
      } else if (action === "删除") {
        await invoke("delete_tag", { tagId: source.tag_id });
        updateFilter(source.name, "");
      } else return;
      dialog.current?.close();
      notify("类目已" + action);
      await refresh();
    } catch (reason) { setError(String(reason)); }
    finally { setSaving(false); }
  }

  return <section className="library-panel settings-panel directory categories" aria-label="类目管理">
    <div className="directory-tools">
      <label className="search-field"><Search size={16}/><input aria-label="搜索类目" type="search" placeholder="搜索类目名称" value={query} onChange={e => setQuery(e.target.value)}/></label>
      <select aria-label="类目使用情况" value={scope} onChange={e => setScope(e.target.value)}>
        <option value="">全部类目</option><option value="used">已使用</option><option value="unused">未使用</option>
      </select>
      <button className="button primary" disabled={busy} onClick={() => open("新增")}><Plus size={16}/>新增类目</button>
    </div>
    <div className="directory-scroll">
      <table><thead><tr><th>类目名称</th><th>主类目商品数</th><th>直接关联文案数</th><th>操作</th></tr></thead>
        <tbody>{matches.map(tag => <tr key={tag.tag_id}>
          <td title={tag.name}>{tag.name}</td><td>{counts.get(tag.tag_id) ?? 0}</td><td>{tag.usage_count}</td>
          <td><div className="product-actions">
            <button className="link-button" disabled={busy} onClick={() => open("改名", tag)}>改名</button>
            <button className="link-button" disabled={busy || categories.length < 2} onClick={() => open("合并", tag)}>合并</button>
            <button className="link-button danger" disabled={busy} onClick={() => open("删除", tag)}>删除</button>
          </div></td>
        </tr>)}</tbody>
      </table>
      {!matches.length && <p>{busy ? "加载中…" : categories.length ? "没有匹配的类目" : "点击「新增类目」创建第一个类目。"}</p>}
    </div>
    <div className="directory-footer"><span>共 {matches.length} 个类目</span>
      {(query || scope) && <button className="link-button" onClick={() => { setQuery(""); setScope(""); }}>清空条件</button>}
    </div>
    <dialog className="batch product-editor" ref={dialog} aria-labelledby="category-title" onCancel={e => { if (saving) e.preventDefault(); }}>
      <form onSubmit={submit}>
        <h2 id="category-title">{action}类目</h2>
        {source && <p>「{source.name}」是 {counts.get(source.tag_id) ?? 0} 个商品的主类目，直接关联 {source.usage_count} 条文案。</p>}
        {editing && <label>类目名称<input autoFocus required value={value} onChange={e => { setValue(e.target.value); setError(""); }}/></label>}
        {action === "合并" && <label>合并到<select required value={value} onChange={e => setValue(e.target.value)}>
          <option value="">选择目标类目</option>
          {categories.filter(tag => tag.tag_id !== source?.tag_id).map(tag => <option key={tag.tag_id} value={tag.tag_id}>{tag.name}</option>)}
        </select></label>}
        {action === "合并" && <p>原类目将移除，商品和文案关联转入目标类目，重复关联自动去重。</p>}
        {action === "删除" && <p>删除后，相关商品的主类目将清空，文案上的该类目标签将移除。商品和文案均保留。</p>}
        {error && <p role="alert">{error}</p>}
        <div className="drawer-actions">
          <button className="button" type="button" disabled={saving} onClick={() => dialog.current?.close()}>取消</button>
          <button className={action === "删除" ? "button danger-button" : "button primary"} disabled={saving || (editing && (!value.trim() || value.trim() === source?.name)) || (action === "合并" && !target)}>确认{action}</button>
        </div>
      </form>
    </dialog>
  </section>;
}

function ProductDirectory({ products, categories, busy, refresh, notify, toggleProduct, removeProduct }: {
  products: Product[];
  categories: TagRecord[];
  busy: boolean;
  refresh: () => Promise<void>;
  notify: (text: string) => void;
  toggleProduct: (product: Product) => Promise<void>;
  removeProduct: (product: Product) => Promise<void>;
}) {
  const [search, setSearch] = useState("");
  const [category, setCategory] = useState("");
  const [status, setStatus] = useState("");
  const [page, setPage] = useState(0);
  const [editing, setEditing] = useState<Product>();
  const [name, setName] = useState("");
  const [label, setLabel] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const editor = useRef<HTMLDialogElement>(null);
  const table = useRef<HTMLDivElement>(null);
  const query = search.trim().toLowerCase();
  const matches = products.filter(item =>
    (!status || String(item.is_active) === status) &&
    (!category || (item.primary_category_tag_id || "none") === category) &&
    [item.name, item.product_id, item.primary_category].some(field => field?.toLowerCase().includes(query)));
  const pageSize = 50;
  const pages = Math.max(1, Math.ceil(matches.length / pageSize));
  const current = Math.min(page, pages - 1);

  const existing = categories.find(tag => tag.name.toLowerCase() === label.trim().toLowerCase());

  useEffect(() => {
    if (category && category !== "none" && !categories.some(tag => tag.tag_id === category)) setCategory("");
  }, [category, categories]);
  useEffect(() => { setPage(0); }, [search, category, status]);
  useEffect(() => { table.current?.scrollTo(0, 0); }, [search, category, status, current]);

  function openEditor(product?: Product) {
    setEditing(product);
    setName(product?.name ?? "");
    setLabel(product?.primary_category ?? "");
    setError("");
    editor.current?.showModal();
  }

  async function save(event: React.FormEvent) {
    event.preventDefault();
    if (saving || !name.trim()) return;
    if (products.some(item => item.name === name.trim() && item.product_id !== editing?.product_id)) {
      setError("已有同名商品，请修改名称。");
      return;
    }
    setSaving(true);
    try {
      const payload = {
        name: name.trim(),
        primaryCategoryId: existing?.tag_id ?? null,
        categoryName: existing ? null : label.trim() || null,
      };
      if (editing) await invoke("update_product", { ...payload, productId: editing.product_id });
      else await invoke("create_product", payload);
      editor.current?.close();
      notify(editing ? "商品已更新" : "已新增商品「" + payload.name + "」");
      await refresh();
    } catch (reason) {
      setError("保存失败，" + String(reason));
    } finally { setSaving(false); }
  }

  async function copyId(id: string) {
    try { await copyText(id); notify("已复制商品 ID"); }
    catch (reason) { notify(String(reason)); }
  }

  return <section aria-label="商品档案" className="library-panel settings-panel directory">
    <div className="directory-tools">
      <label className="search-field"><Search size={16}/><input type="search" aria-label="搜索商品" placeholder="搜索商品名称、ID 或类目" value={search} onChange={e => setSearch(e.target.value)}/></label>
      <select aria-label="筛选主类目" value={category} onChange={e => setCategory(e.target.value)}>
        <option value="">全部类目</option><option value="none">未设主类目</option>
        {categories.map(tag => <option key={tag.tag_id} value={tag.tag_id}>{tag.name}</option>)}
      </select>
      <select aria-label="筛选商品状态" value={status} onChange={e => setStatus(e.target.value)}>
        <option value="">全部状态</option><option value="1">启用</option><option value="0">停用</option>
      </select>
      <button className="button primary" disabled={busy} onClick={() => openEditor()}><Plus size={16}/>新增商品</button>
    </div>
    <div className="directory-scroll" ref={table}>
      <table><thead><tr><th>商品名称</th><th>主类目</th><th>关联文案</th><th>状态</th><th>操作</th></tr></thead>
        <tbody>{matches.slice(current * pageSize, (current + 1) * pageSize).map(item =>
          <tr key={item.product_id}>
            <td><div className="product-name"><strong title={item.name}>{item.name}</strong>
              <button title={"复制商品 ID · " + item.product_id} aria-label={"复制商品 ID " + item.name} onClick={() => void copyId(item.product_id)}><Copy size={13}/></button>
            </div></td>
            <td title={item.primary_category ?? "未设主类目"}>{item.primary_category || "—"}</td>
            <td>{item.claim_count.toLocaleString()}</td>
            <td><span className={item.is_active ? "enabled" : "disabled"}>{item.is_active ? "启用" : "停用"}</span></td>
            <td><div className="product-actions">
              <button className="link-button" disabled={busy} onClick={() => openEditor(item)}>编辑</button>
              <button className="link-button" disabled={busy} onClick={() => void toggleProduct(item)}>{item.is_active ? "停用" : "启用"}</button>
              <button className="link-button danger" disabled={busy} onClick={() => void removeProduct(item)}>删除</button>
            </div></td>
          </tr>)}</tbody>
      </table>
      {!matches.length && <p>{busy ? "加载中…" : products.length ? "没有匹配的商品" : "暂无商品，点击右上角「新增商品」开始录入。"}</p>}
    </div>
    <div className="directory-footer">
      <span>共 {matches.length} 个商品</span>
      {(search || category || status) && <button className="link-button" onClick={() => { setSearch(""); setCategory(""); setStatus(""); }}>清空条件</button>}
      {pages > 1 && <><span>{current + 1} / {pages} 页</span>
        <button className="button" disabled={!current} onClick={() => setPage(current - 1)}>上一页</button>
        <button className="button" disabled={current + 1 >= pages} onClick={() => setPage(current + 1)}>下一页</button></>}
    </div>
    <dialog ref={editor} className="batch product-editor" aria-labelledby="product-title" onCancel={e => { if (saving) e.preventDefault(); }}>
      <form onSubmit={save}>
        <h2 id="product-title">{editing ? "编辑商品" : "新增商品"}</h2>
        <label>商品名称<input required autoFocus value={name} onChange={e => { setName(e.target.value); setError(""); }} placeholder="输入商品名称"/></label>
        <label>商品主类目<input type="search" list="category-names" value={label} onChange={e => setLabel(e.target.value)} placeholder="选择已有类目或输入新类目"/></label>
        <datalist id="category-names">{categories.map(tag => <option key={tag.tag_id} value={tag.name}/>)}</datalist>
        <p>{!label.trim() ? "留空则不设主类目。输入新名称，保存时一并创建。" : existing ? "使用已有类目「" + existing.name + "」" : "保存时新建类目「" + label.trim() + "」"}</p>
        {error && <p role="alert">{error}</p>}
        <div className="drawer-actions"><button type="button" className="button" disabled={saving} onClick={() => editor.current?.close()}>取消</button>
          <button className="button primary" disabled={saving || !name.trim()}>保存商品</button></div>
      </form>
    </dialog>
  </section>;
}

function App() {
  const [page, setPage] = useState<Page>("library");
  const [library, setLibrary] = useState<LibraryResult | null>(null);
  const [tags, setTags] = useState<TagRecord[]>([]);
  const [products, setProducts] = useState<Product[]>([]);
  const [librarySearch, setLibrarySearch] = useState("");
  const [reviewSearch, setReviewSearch] = useState("");
  const [keyword, setKeyword] = page === "review" ? [reviewSearch, setReviewSearch] as const : [librarySearch, setLibrarySearch] as const;
  const [compact, setCompact] = useState(() => readPreference("library.view") !== "list");
  const [collapsed, setCollapsed] = useState(() => readPreference("library.collapsed") === "true");
  const [multi, setMulti] = useState(false);
  const [selected, setSelected] = useState<string[]>([]);
  const [batchTags, setBatchTags] = useState<string[]>([]);
  const [batchProducts, setBatchProducts] = useState<string[]>([]);
  const [toast, setToast] = useState("");
  const searchInput = useRef<HTMLInputElement>(null);
  const batch = useRef<HTMLDialogElement>(null);
  const [selectedTags, setSelectedTags] = useState<GroupValues>(emptyGroups);
  const [selectedProducts, setSelectedProducts] = useState<string[]>([]);
  const [minLength, setMinLength] = useState("");
  const [maxLength, setMaxLength] = useState("");
  const [reviewStatus, setReviewStatus] = useState("pending");
  const [paging, setPaging] = useState({ filters: "", offset: 0 });
  const [message, setMessage] = useState(initialMessage);
  const [busy, setBusy] = useState(false);
  const [activeClaim, setActiveClaim] = useState<Claim | null>(null);
  const [creatingClaim, setCreatingClaim] = useState(false);
  const [claimText, setClaimText] = useState("");
  const [claimStatus, setClaimStatus] = useState("pending");
  const [sentenceType, setSentenceType] = useState("");
  const [tagDraft, setTagDraft] = useState<GroupValues>(emptyGroups);
  const [tagInput, setTagInput] = useState<Partial<Record<TagGroup, string>>>({});
  const dialog = useRef<HTMLDialogElement>(null);
  const refreshSequence = useRef(0);
  const [productDraft, setProductDraft] = useState<string[]>([]);
  const [settingsTab, setSettingsTab] = useState("商品档案");
  const [mergeTargets, setMergeTargets] = useState<Record<string, string>>({});
  const [pendingSuggestions, setPendingSuggestions] = useState<TagSuggestion[] | null>(null);
  const [imageFolder, setImageFolder] = useState(() => readPreference("market-library.agent-image-folder"));
  const [defaultProductId, setDefaultProductId] = useState(() => readPreference("market-library.agent-default-product"));

  const pageTitle = useMemo(() => ({
    library: "文案库",
    review: "审核",
    settings: "设置",
  })[page], [page]);

  const pageSize = page === "library" ? 300 : 50;
  const filters = JSON.stringify([page, keyword, selectedTags, selectedProducts, minLength, maxLength, reviewStatus]);
  const offset = paging.filters === filters ? paging.offset : 0;

  const invalidLength = page === "library" && !!maxLength && Number(minLength) > Number(maxLength);
  const refresh = useCallback(async (includeCatalog = true) => {
    const sequence = ++refreshSequence.current;
    if (invalidLength) {
      setLibrary(null);
      setBusy(false);
      return;
    }
    setBusy(true);
    try {
      const query: Record<string, unknown> = { keyword, tags: page === "library" ? selectedTags : {}, limit: pageSize, offset };
      if (page === "library" && selectedProducts.length) query.product_ids = selectedProducts;
      if (page === "library" && minLength !== "") query.min_length = Number(minLength);
      if (page === "library" && maxLength !== "") query.max_length = Number(maxLength);
      if (page === "review") query.review_status = reviewStatus;
      const [result, tagResult, productResult] = await Promise.all([
        invoke<LibraryResult>("query_claims", { query }),
        includeCatalog ? invoke<{ items: TagRecord[] }>("list_tags") : null,
        includeCatalog ? invoke<{ items: Product[] }>("list_products") : null,
      ]);
      if (sequence !== refreshSequence.current) return;
      if (offset > 0 && offset >= result.total) {
        setPaging({ filters, offset: Math.max(0, Math.floor((result.total - 1) / pageSize) * pageSize) });
      }
      setLibrary(result);
      if (tagResult) { setTags(tagResult.items); catalogLoaded.current = true; }
      if (productResult) setProducts(productResult.items);
      setMessage((current) => current === initialMessage || current.startsWith("本地服务连接失败") ? "本地文案库已连接。" : current);
    } catch (error) {
      if (sequence === refreshSequence.current) { setLibrary(null); setMessage("本地服务连接失败：" + String(error)); }
    } finally {
      if (sequence === refreshSequence.current) setBusy(false);
    }
  }, [invalidLength, filters, keyword, maxLength, minLength, offset, page, pageSize, reviewStatus, selectedProducts, selectedTags]);

  const catalogLoaded = useRef(false);
  useEffect(() => {
    setSelected([]);
    window.scrollTo(0, 0);
    setBusy(true);
    const timer = window.setTimeout(() => void refresh(page === "settings" || !catalogLoaded.current), keyword ? 150 : 0);
    return () => {
      window.clearTimeout(timer);
      refreshSequence.current++;
    };
  }, [refresh, keyword, page]);
  useEffect(() => {
    if (!toast) return;
    const timer = window.setTimeout(() => setToast(""), 1800);
    return () => window.clearTimeout(timer);
  }, [toast]);
  useEffect(() => {
    function dismiss(event: Event) {
      if (!(event.target as Element).closest?.(".filter-group")) closeFilterMenus();
    }
    function shortcuts(event: KeyboardEvent) {
      if (event.key === "Escape") closeFilterMenus();
      if (event.ctrlKey && event.key.toLowerCase() === "k" && !document.querySelector("dialog[open]") && searchInput.current) {
        event.preventDefault();
        closeFilterMenus();
        searchInput.current.select();
      }
    }
    document.addEventListener("pointerdown", dismiss);
    document.addEventListener("keydown", shortcuts);
    return () => {
      document.removeEventListener("pointerdown", dismiss);
      document.removeEventListener("keydown", shortcuts);
    };
  }, []);
  useEffect(() => { if (activeClaim && !dialog.current?.open) dialog.current?.showModal(); }, [activeClaim]);
  useEffect(() => {
    try {
      window.localStorage.setItem("library.view", compact ? "compact" : "list");
      window.localStorage.setItem("library.collapsed", String(collapsed));
      window.localStorage.setItem("market-library.agent-image-folder", imageFolder);
      window.localStorage.setItem("market-library.agent-default-product", defaultProductId);
    } catch {
      setMessage("本地偏好无法保存，请检查应用数据目录权限。");
    }
  }, [defaultProductId, imageFolder, compact, collapsed]);

  const categories = useMemo(() => tags.filter((tag) => tag.tag_group === "category"), [tags]);

  function toggleTag(group: TagGroup, name: string) {
    setSelectedTags((current) => {
      const values = current[group];
      return { ...current, [group]: values.includes(name) ? values.filter((value) => value !== name) : [...values, name] };
    });
  }

  function toggleSelectedProduct(productId: string) {
    setSelectedProducts((current) => current.includes(productId)
      ? current.filter((id) => id !== productId)
      : [...current, productId]);
  }

  function closeFilterMenus() {
    document.querySelectorAll<HTMLDetailsElement>(".filter-group[open]").forEach((menu) => { menu.open = false; });
  }

  function openClaim(claim: Claim) {
    const draft = emptyGroups();
    for (const group of tagGroups) draft[group.key] = [...(claim.tags[group.key] ?? [])];
    setTagDraft(draft);
    setTagInput({});
    setProductDraft(claim.products.map((product) => product.product_id));
    setClaimText(claim.text);
    setClaimStatus(claim.review_status);
    setSentenceType(claim.sentence_type ?? "");
    setCreatingClaim(false);
    setActiveClaim(claim);
  }

  function openNewClaim() {
    setTagDraft(emptyGroups());
    setTagInput({});
    setProductDraft([]);
    setClaimText("");
    setClaimStatus("pending");
    setSentenceType("");
    setCreatingClaim(true);
    setActiveClaim({ claim_id: "", updated_at: "", text: "", risk_level: "none", review_status: "pending", tags: {}, products: [] });
  }

  function addTag(group: TagGroup) {
    const name = tagInput[group]?.trim();
    if (!name) return;
    setTagDraft((current) => ({ ...current, [group]: [...new Set([...current[group], name])] }));
    setTagInput((current) => ({ ...current, [group]: "" }));
  }

  async function saveClaimLinks() {
    if (!activeClaim) return;
    setBusy(true);
    try {
      const groups = { ...tagDraft };
      for (const { key } of tagGroups) {
        const name = tagInput[key]?.trim();
        if (name) groups[key] = [...new Set([...groups[key], name])];
      }
      const payload = { text: claimText, status: claimStatus, sentenceType: sentenceType || null, groups, productIds: productDraft };
      if (creatingClaim) {
        await invoke("create_claim", payload);
        setMessage("文案已创建并保存关联，当前为待审核状态。");
      } else {
        await invoke("edit_claim", { ...payload, claimId: activeClaim.claim_id, updatedAt: activeClaim.updated_at });
        setMessage("文案、标签、审核状态和商品关联已保存。");
      }
      setActiveClaim(null);
      await refresh();
    } catch (error) {
      setMessage("保存关联失败：" + String(error));
    } finally {
      setBusy(false);
    }
  }

  async function toggleProduct(product: Product) {
    const isActive = product.is_active !== 1;
    try {
      await invoke("set_product_active", { productId: product.product_id, isActive });
      setMessage(isActive ? "商品已启用。" : "商品已停用。现有文案关联会保留。 ");
      await refresh();
    } catch (error) {
      setMessage("商品状态更新失败：" + String(error));
    }
  }

  async function removeProduct(product: Product) {
    if (!window.confirm("删除商品“" + product.name + "”会解除它与 " + product.claim_count + " 条文案的关联，文案本身不会删除。继续吗？")) return;
    try {
      await invoke("delete_product", { productId: product.product_id });
      if (defaultProductId === product.product_id) setDefaultProductId("");
      setMessage("商品已删除，关联文案已保留。");
      await refresh();
    } catch (error) {
      setMessage("删除商品失败：" + String(error));
    }
  }

  async function removeClaim() {
    if (!activeClaim || creatingClaim) return;
    const preview = claimText.length > 80 ? claimText.slice(0, 80) + "…" : claimText;
    if (!window.confirm("永久删除这条文案及其 " + Object.values(activeClaim.tags).reduce((count, labels) => count + (labels?.length ?? 0), 0) + " 项标签关联和 " + activeClaim.products.length + " 项商品关联？\n\n" + preview)) return;
    setBusy(true);
    try {
      await invoke("delete_claim", { claimId: activeClaim.claim_id });
      dialog.current?.close();
      setMessage("文案及其关联已删除。");
      await refresh();
    } catch (error) {
      setMessage("删除文案失败：" + String(error));
    } finally {
      setBusy(false);
    }
  }

  async function rename(tag: TagRecord) {
    const name = window.prompt("输入新的标签名称", tag.name)?.trim();
    if (!name || name === tag.name) return;
    try {
      await invoke("rename_tag", { tagId: tag.tag_id, name });
      setMessage("标签“" + tag.name + "”已改名。");
      await refresh();
    } catch (error) {
      setMessage("标签改名失败：" + String(error));
    }
  }

  async function merge(tag: TagRecord) {
    const targetId = mergeTargets[tag.tag_id];
    if (!targetId) return;
    const target = tags.find((item) => item.tag_id === targetId);
    if (!target || !window.confirm("将“" + tag.name + "”的 " + tag.usage_count + " 条关联合并到“" + target.name + "”？")) return;
    try {
      await invoke("merge_tags", { sourceId: tag.tag_id, targetId });
      setMessage("标签“" + tag.name + "”已合并到“" + target.name + "”。");
      await refresh();
    } catch (error) {
      setMessage("标签合并失败：" + String(error));
    }
  }

  async function removeTag(tag: TagRecord) {
    if (!window.confirm("删除“" + tag.name + "”会移除 " + tag.usage_count + " 条文案关联。继续吗？")) return;
    try {
      await invoke("delete_tag", { tagId: tag.tag_id });
      setMessage("标签“" + tag.name + "”及其文案关联已删除。");
      await refresh();
    } catch (error) {
      setMessage("标签删除失败：" + String(error));
    }
  }

  async function exportApproved() {
    try {
      const result = await invoke<{ path: string; count: number }>("export_approved");
      setMessage("已导出 " + result.count + " 条审核通过的文案，文件位于 " + result.path);
    } catch (error) {
      setMessage("导出失败：" + String(error));
    }
  }

  async function importBatch(event: React.ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (!file) return;
    setBusy(true);
    try {
      const batchData = JSON.parse(await file.text());
      const result = await invoke<{ inserted: number; duplicates: number; supplemented_claims: number; supplemented_relations: number; failed: number; errors: Array<{ row: number; error: string }> }>("import_batch", { batchData });
      const errors = result.errors.slice(0, 5).map(({ row, error }) => " #" + row + ": " + error).join("；");
      setMessage("导入完成：新增 " + result.inserted + "，已存在 " + result.duplicates + "，为 " + result.supplemented_claims + " 条文案补充 " + result.supplemented_relations + " 项关联，失败 " + result.failed + "。" + errors + (result.failed > 5 ? "；另有 " + (result.failed - 5) + " 行失败。" : ""));
      await refresh();
    } catch (error) {
      setMessage("批次导入失败：" + String(error));
    } finally {
      event.target.value = "";
      setBusy(false);
    }
  }

  async function exportTagAudit() {
    try {
      const result = await invoke<{ path: string; count: number }>("export_tag_audit");
      setMessage("已导出 " + result.count + " 个标签的名称、分组和使用次数到 " + result.path);
    } catch (error) {
      setMessage("标签清单导出失败：" + String(error));
    }
  }

  async function openSkillFolder() {
    try {
      const path = await invoke<string>("open_skill_folder");
      setMessage("已打开图片分析 Skill 文件夹：" + path);
    } catch (error) {
      setMessage("无法打开 Skill 文件夹：" + String(error));
    }
  }

  async function copyAgentPrompt() {
    if (!imageFolder.trim()) {
      setMessage("请先填写常用图片文件夹。路径只保存在本机。");
      return;
    }

    try {
      const product = products.find((item) => item.product_id === defaultProductId && item.is_active === 1);
      const productInstruction = product
        ? ["商品名称：" + product.name, "商品 ID：" + product.product_id].join("\n")
        : "没有预设商品。请先根据图片和用户说明匹配已有商品，不能猜商品 ID。若无法确认，先向我询问，不要导入。";
      const prompt = [
        "请使用已安装的 $market-claims-import 逐张分析商品图片，保留原文、数字、限定语和标点。",
        "图片文件夹：" + imageFolder.trim(),
        productInstruction,
        "",
        "请使用已配置的 market-library MCP 服务。先调用 list_products 确认商品 ID，需要时调用 list_tags 复用合适标签。",
        "分析结束后调用 import_batch 工具，把完整批次放在 batch_data 中直接写入本机文案知识库。batch.default_product_id 使用已确认的商品 ID。不要通过点击或模拟操作桌面软件导入，也不要把 CLI/文件交给用户当作已入库。",
        "核对 MCP 工具返回结果，再如实报告 inserted、duplicates、supplemented_claims、supplemented_relations 和 failed。工具不可用或导入失败时明确报告失败并交付 JSON 批次文件，不能声称已存入。",
      ].join("\n");
      await copyText(prompt);
      setToast("已复制分析并入库提示词");
    } catch (error) {
      setMessage("复制提示词失败：" + String(error));
    }
  }

  async function copyMcpConfig() {
    try {
      const context = await invoke<{ mcp_config: unknown }>("get_agent_context");
      await copyText(JSON.stringify(context.mcp_config, null, 2));
      setMessage("已复制 MCP 配置。请粘贴到 Agent 的 MCP 配置文件并重启 Agent，再复制分析提示词。");
    } catch (error) {
      setMessage("复制 MCP 配置失败：" + String(error));
    }
  }

  async function loadTagSuggestions(event: React.ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (!file) return;
    try {
      const suggestions = JSON.parse(await file.text()) as TagSuggestion[];
      if (!Array.isArray(suggestions)) throw new Error("建议文件顶层必须是数组");
      for (const [index, suggestion] of suggestions.entries()) {
        if (!suggestion || typeof suggestion !== "object" || !["rename", "merge", "delete"].includes(suggestion.action)
          || typeof suggestion.tag_id !== "string" || !suggestion.tag_id.trim()
          || (suggestion.action === "rename" && (typeof suggestion.name !== "string" || !suggestion.name.trim()))
          || (suggestion.action === "merge" && (typeof suggestion.target_id !== "string" || !suggestion.target_id.trim()))) {
          throw new Error("第 " + (index + 1) + " 条建议格式无效");
        }
      }
      setPendingSuggestions(suggestions);
      setMessage("已载入 " + suggestions.length + " 条整理建议，确认后才会写入数据库。");
    } catch (error) {
      setPendingSuggestions(null);
      setMessage("建议文件读取失败：" + String(error));
    } finally {
      event.target.value = "";
    }
  }

  async function applySuggestions() {
    if (!pendingSuggestions || !window.confirm("将按预览的标签整理建议批量修改数据库吗？")) return;
    try {
      const result = await invoke<{ applied: number }>("apply_tag_suggestions", { suggestions: pendingSuggestions });
      setPendingSuggestions(null);
      setMessage("已执行 " + result.applied + " 条已确认的标签整理建议。");
      await refresh();
    } catch (error) {
      setMessage("执行建议失败，变更未完成：" + String(error));
    }
  }

  async function changeReviewStatus(claim: Claim, status: "approved" | "rejected") {
    setBusy(true);
    try {
      await invoke("set_review_status", { claimId: claim.claim_id, updatedAt: claim.updated_at, status });
      setMessage(status === "approved" ? "文案已标记为通过。" : "文案已标记为拒绝。");
      await refresh();
    } catch (error) {
      setMessage("审核状态更新失败：" + String(error));
    } finally {
      setBusy(false);
    }
  }

  function changePage(nextOffset: number) {
    setPaging({ filters, offset: nextOffset });
    window.scrollTo(0, 0);
  }

  function toggle(values: string[], id: string) {
    return values.includes(id) ? values.filter(value => value !== id) : [...values, id];
  }

  const chosen = library?.items.filter(item => selected.includes(item.claim_id)) ?? [];
  async function copyClaims(items: Claim[]) {
    try {
      await copyText(items.map(item => item.text).join("\n"));
      setToast("已复制 " + items.length + " 条文案");
    } catch (error) { setToast(String(error)); }
  }

  async function appendLinks() {
    setBusy(true);
    try {
      const versions = Object.fromEntries(chosen.map(item => [item.claim_id, item.updated_at]));
      await invoke("append_links", { versions, tagIds: batchTags, productIds: batchProducts });
      batch.current?.close();
      setToast("已更新 " + chosen.length + " 条文案");
      setSelected([]);
      setMulti(false);
      await refresh();
    } catch (error) {
      window.alert(String(error));
    } finally { setBusy(false); }
  }

  const activeProducts = products.filter(product => product.is_active === 1);
  function renderFilters() {
    const removableTags = tagGroups.flatMap(({ key, label }) => selectedTags[key].map((name) => ({ key, label, name })));
    return <div className="tools">
      <div className="tool-row">
        <label className="search-field"><Search size={17}/><input type="search" ref={searchInput} aria-label="搜索文案原文" value={keyword} onChange={event => setKeyword(event.target.value)} placeholder="搜索文案原文" /><kbd>Ctrl K</kbd></label>
        {page === "library" && <>
          <button className="button" aria-pressed={multi} onClick={() => { setMulti(!multi); setSelected([]); }}><ListChecks size={16}/>{multi ? "退出多选" : "多选"}</button>
          <div className="switch"><button aria-pressed={compact} onClick={() => setCompact(true)}><LayoutGrid size={15}/>紧凑</button><button aria-pressed={!compact} onClick={() => setCompact(false)}><List size={16}/>列表</button></div>
        </>}
        {page === "review" && <label className="select-field"><span>状态</span><select aria-label="审核状态" value={reviewStatus} onChange={(event) => setReviewStatus(event.target.value)}><option value="pending">待审</option><option value="approved">已通过</option><option value="rejected">已拒绝</option></select></label>}
      </div>
      {page === "library" && <div className="filter-workspace">
        {activeProducts.length > 0 && <ChoiceMenu label="商品" options={activeProducts.map(item => ({id:item.product_id, name:item.name}))} selected={selectedProducts} toggle={toggleSelectedProduct}/>}
        {tagGroups.map(group => {
          const options = tags.filter(tag => tag.tag_group === group.key).map(tag => ({id:tag.name, name:tag.name}));
          return options.length > 0 && <ChoiceMenu key={group.key} label={group.label} options={options} selected={selectedTags[group.key]} toggle={name => toggleTag(group.key, name)}/>;
        })}
        {page === "library" && <div className="length-filter" aria-label="字数范围"><span>字数</span><input aria-label="最少字数" type="text" maxLength={9} inputMode="numeric" pattern="[0-9]*" placeholder="不限" value={minLength} onChange={(event) => { if (/^\d*$/.test(event.target.value)) setMinLength(event.target.value); }} /><span>到</span><input aria-label="最多字数" type="text" maxLength={9} inputMode="numeric" pattern="[0-9]*" placeholder="不限" value={maxLength} onChange={(event) => { if (/^\d*$/.test(event.target.value)) setMaxLength(event.target.value); }} /><span>字</span></div>}
        {(keyword || Object.values(selectedTags).some((values) => values.length) || selectedProducts.length > 0 || minLength !== "" || maxLength !== "") && <button className="link-button" onClick={() => { closeFilterMenus(); setKeyword(""); setSelectedTags(emptyGroups()); setSelectedProducts([]); setMinLength(""); setMaxLength(""); }}>清空条件</button>}
        {(removableTags.length > 0 || selectedProducts.length > 0 || minLength !== "" || maxLength !== "") && <div className="active-filters">{removableTags.map(({ key, label, name }) => <button className="filter-chip selected" key={key + name} aria-label={"移除条件 " + label + " " + name} onClick={() => { closeFilterMenus(); toggleTag(key, name); }}>{label} · {name} ×</button>)}{selectedProducts.map((productId) => { const product = products.find((item) => item.product_id === productId); return <button className="filter-chip selected" key={productId} aria-label={"移除条件 商品 " + product?.name} onClick={() => { closeFilterMenus(); toggleSelectedProduct(productId); }}>商品 · {product?.name ?? productId} ×</button>; })}{(minLength !== "" || maxLength !== "") && <button className="filter-chip selected" aria-label="移除字数范围" onClick={() => { setMinLength(""); setMaxLength(""); }}>字数 · {minLength || 0}–{maxLength || "不限"} ×</button>}</div>}
      </div>}
      {page === "library" && multi && <div className="selection">
        <label><input type="checkbox" checked={!!chosen.length && chosen.length === library?.items.length} onChange={e => setSelected(e.target.checked ? library?.items.map(item => item.claim_id) ?? [] : [])}/> 本页全选</label>
        已选 {chosen.length} 条
        <button className="button" disabled={!chosen.length || busy} onClick={() => void copyClaims(chosen)}>复制所选</button>
        <button className="button primary" disabled={!chosen.length || busy} onClick={() => { setBatchTags([]); setBatchProducts([]); batch.current?.showModal(); }}>追加标签 / 商品</button>
      </div>}
    </div>;
  }

  function renderClaim(claim: Claim) {
    const needle = keyword.trim();
    const text = needle ? claim.text.split(needle).map((part, i) => <span key={i}>{i > 0 && <mark>{needle}</mark>}{part}</span>) : claim.text;
    const selecting = page === "library" && multi;
    const checked = selecting && selected.includes(claim.claim_id);
    const open = () => selecting ? setSelected(toggle(selected, claim.claim_id)) : openClaim(claim);
    const copy = <button className="copy" title="复制原文" aria-label={"复制 " + claim.text} onClick={() => void copyClaims([claim])}><Copy size={14}/></button>;
    const check = selecting && <span className="check">{checked ? "✓" : ""}</span>;
    if (page === "library" && compact) {
      return <div key={claim.claim_id} className="phrase" data-selected={checked}>
        <button className="phrase-open" title={claim.text} aria-pressed={selecting ? checked : undefined} onClick={open}>{check}{text}</button>
        {copy}
      </div>;
    }
    const visibleTags = tagGroups.flatMap((group) => (claim.tags[group.key] ?? []).map((name) => ({ group: group.key, name })));
    return <article className="claim-row" data-selected={checked} key={claim.claim_id}>
      <button className="claim-open" onClick={open} aria-pressed={selecting ? checked : undefined}>
        <span className="claim-text">{check}{text}</span>
        <span className="tag-list">{visibleTags.map(({ group, name }) => <Tag key={group + "-" + name} tone={group === "risk" ? "red" : group === "angle" ? "green" : group === "carrier" ? "blue" : "neutral"}>{name}</Tag>)}{claim.products.map((product) => <Tag key={product.product_id} tone="product">{product.name}</Tag>)}</span>
      </button>
      <div className="claim-meta">{copy}<Tag tone={claim.risk_level === "high" ? "red" : "neutral"}>{claim.risk_level === "none" ? "未标风险" : claim.risk_level}</Tag><Tag tone={claim.review_status === "pending" ? "amber" : claim.review_status === "approved" ? "green" : "red"}>{claim.review_status === "pending" ? "待审" : claim.review_status === "approved" ? "已通过" : "已拒绝"}</Tag>{page === "review" && claim.review_status === "pending" && <><button className="link-button" disabled={busy} onClick={() => void changeReviewStatus(claim, "approved")}>通过</button><button className="link-button danger" disabled={busy} onClick={() => void changeReviewStatus(claim, "rejected")}>拒绝</button></>}</div>
    </article>;
  }

  return (
    <div className={collapsed ? "shell collapsed" : "shell"}>
      <aside className="sidebar">
        <div className="brand"><div className="brand-mark"><span /></div><strong>文案知识库</strong></div>
        <nav className="navigation" aria-label="主导航">
          {([["library", BookOpen, "文案库"], ["review", ClipboardCheck, "审核"], ["settings", Settings, "设置"]] as const).map(([key, Icon, label]) =>
            <button key={key} title={label} aria-label={label} className={page === key ? "nav-item active" : "nav-item"} onClick={() => { if (page !== key) setLibrary(null); setPage(key); setMulti(false); }}>
              <Icon size={17}/><span>{label}</span>{key === "review" && !!library?.pending && <small title="待审核">{library.pending}</small>}
            </button>)}
        </nav>
        <div className="sidebar-bottom"><button className="nav-item collapse" title={collapsed ? "展开侧栏" : "收起侧栏"} onClick={() => setCollapsed(!collapsed)}><PanelLeft size={17}/><span>收起侧栏</span></button></div>
      </aside>
      <main className="workspace">
        <section className="page-content phrase-library">
          <div className="page-heading"><h1>{pageTitle}{page !== "settings" && library && <small>{library.total.toLocaleString()} 条</small>}</h1>
            <div className="heading-actions">
              <button className="button" title="刷新" onClick={() => void refresh()} disabled={busy}><RefreshCw size={15}/></button>
              {page === "library" && <>
                <label className="button file-button"><Upload size={15}/>导入批次<input type="file" accept="application/json,.json" onChange={event => void importBatch(event)} disabled={busy}/></label>
                <button className="button" disabled={busy} onClick={() => void exportApproved()}><Download size={15}/>导出已通过文案</button>
                <button className="button primary" onClick={openNewClaim}><Plus size={16}/>新增文案</button>
              </>}
            </div>
          </div>
          {page === "settings" ? <>
            <nav className="settings-tabs" aria-label="设置分区">
              {["商品档案", "类目管理", "标签管理", "本地 Agent 调用", "关于软件"].map(tab =>
                <button key={tab} aria-pressed={settingsTab === tab} onClick={() => setSettingsTab(tab)}>{tab}</button>)}
            </nav>
            {settingsTab === "商品档案" && <ProductDirectory products={products} categories={categories} busy={busy}
              refresh={refresh} notify={setToast} toggleProduct={toggleProduct} removeProduct={removeProduct}/>}
            {settingsTab === "类目管理" && <CategoryDirectory categories={categories} products={products} busy={busy}
              refresh={refresh} notify={setToast} updateFilter={(previous, next) => setSelectedTags(current => current.category.includes(previous) ? ({
                ...current, category: [...new Set(current.category.map(name => name === previous ? next : name).filter(Boolean))],
              }) : current)}/>}
            {settingsTab === "本地 Agent 调用" && (
            <section className="library-panel settings-panel"><div className="panel-header"><div><h2>本地 Agent 调用</h2><p>常用图片目录和默认商品只保存在本机。MCP 让 Agent 直接调用知识库工具。</p></div></div><div className="agent-settings"><label><span>常用图片文件夹</span><input aria-label="常用图片文件夹" value={imageFolder} onChange={(event) => setImageFolder(event.target.value)} placeholder="例如 C:\\商品图片\\春季新品" /></label><label><span>默认商品</span><select aria-label="默认商品" value={defaultProductId} onChange={(event) => setDefaultProductId(event.target.value)}><option value="">暂不预设商品</option>{products.filter((product) => product.is_active === 1).map((product) => <option key={product.product_id} value={product.product_id}>{product.name} · {product.product_id}</option>)}</select></label><div className="agent-actions"><button className="button secondary" onClick={() => void openSkillFolder()}>打开 Skill 文件夹</button><button className="button secondary" onClick={() => void copyMcpConfig()}>复制 MCP 配置</button><button className="button primary" onClick={() => void copyAgentPrompt()}>复制分析并入库提示词</button></div><p className="agent-help">首次使用先复制 MCP 配置，贴入本地 Agent 的 MCP 配置文件并重启 Agent。安装 market-claims-import 后，复制提示词即可按名称调用。Agent 将用 import_batch 直接写入数据库，不能模拟点击软件界面。如果 Agent 未加载 MCP，会明确报工具不可用。</p></div></section>
            )}
            {settingsTab === "标签管理" && (
            <section className="library-panel settings-panel"><div className="panel-header"><div><h2>标签管理</h2><p>类目请在「类目管理」维护。导出清单包含全部标签。</p></div><div className="tag-tools"><label className="button secondary file-button">载入 AI 建议<input type="file" accept="application/json,.json" onChange={(event) => void loadTagSuggestions(event)} /></label><button className="button secondary" onClick={() => void exportTagAudit()}>导出标签清单</button></div></div>{pendingSuggestions && <div className="suggestion-review"><strong>{pendingSuggestions.length} 条建议待确认</strong><div>{pendingSuggestions.map((suggestion, index) => { const source = tags.find((tag) => tag.tag_id === suggestion.tag_id); const target = tags.find((tag) => tag.tag_id === suggestion.target_id); return <p key={index}>{suggestion.action === "rename" ? "改名" : suggestion.action === "merge" ? "合并" : "删除"}　{source?.name ?? suggestion.tag_id}{suggestion.name ? " → " + suggestion.name : target ? " → " + target.name : ""}</p>; })}</div><button className="button primary" onClick={() => void applySuggestions()}>确认并应用</button><button className="button secondary" onClick={() => setPendingSuggestions(null)}>取消</button></div>}<div className="tag-table">{tags.filter(tag => tag.tag_group !== "category").map((tag) => <div className="tag-table-row" key={tag.tag_id}><div><Tag>{tagGroups.find((group) => group.key === tag.tag_group)?.label ?? tag.tag_group}</Tag><strong>{tag.name}</strong></div><span>{tag.usage_count} 条文案</span><div className="tag-actions"><button className="link-button" onClick={() => void rename(tag)}>改名</button><select aria-label={"合并 " + tag.name + " 到"} value={mergeTargets[tag.tag_id] ?? ""} onChange={(event) => setMergeTargets((current) => ({ ...current, [tag.tag_id]: event.target.value }))}><option value="">选择合并目标</option>{tags.filter((candidate) => candidate.tag_group === tag.tag_group && candidate.tag_id !== tag.tag_id).map((candidate) => <option key={candidate.tag_id} value={candidate.tag_id}>{candidate.name}</option>)}</select><button className="link-button" disabled={!mergeTargets[tag.tag_id]} onClick={() => void merge(tag)}>合并</button><button className="link-button danger" onClick={() => void removeTag(tag)}>删除</button></div></div>)}</div></section>
            )}
          </> : <>
            {renderFilters()}
            <section className="library-panel" aria-label="文案记录">
              {library?.items.length ? (
                <div className={page === "library" && compact ? "phrase-grid" : "claim-list"}>
                  {library.items.map(renderClaim)}
                </div>
              ) : <div className="empty-state"><div className="empty-mark">文</div><strong>{invalidLength ? "最少字数不能大于最多字数" : !library ? busy ? "正在加载…" : message : "没有匹配文案"}</strong>{library && <p>请调整搜索或筛选条件，或检查是否已导入文案。</p>}</div>}</section>
          </>}
          {page !== "settings" && library && library.total > pageSize && <nav className="pagination" aria-label="文案列表分页"><span>第 {Math.floor(offset / pageSize) + 1} / {Math.ceil(library.total / pageSize)} 页</span><button className="button" disabled={busy || !offset} onClick={() => changePage(offset - pageSize)}>上一页</button><button className="button" disabled={busy || offset + pageSize >= library.total} onClick={() => changePage(offset + pageSize)}>下一页</button></nav>}
          <footer className="status-line" role="status"><span className={library ? "status-dot" : "status-dot muted"} />{message}</footer>
        </section>
        <Updates visible={page === "settings" && settingsTab === "关于软件"} busy={busy} />
      </main>

      {toast && <div role="status" className="toast">{toast}</div>}
      <dialog className="batch" ref={batch}>
        <div className="drawer-header"><h2>向 {chosen.length} 条文案追加关联</h2><button className="close-button" aria-label="关闭" onClick={() => batch.current?.close()}><X size={16}/></button></div>
        <div className="batch-options">
          {tagGroups.map(group => <fieldset key={group.key}><legend>{group.label}</legend>{tags.filter(tag => tag.tag_group === group.key).map(tag => <button className="filter-chip" key={tag.tag_id} aria-pressed={batchTags.includes(tag.tag_id)} onClick={() => setBatchTags(toggle(batchTags, tag.tag_id))}>{tag.name}</button>)}</fieldset>)}
          <fieldset><legend>商品</legend>{activeProducts.map(item => <button className="filter-chip" key={item.product_id} aria-pressed={batchProducts.includes(item.product_id)} onClick={() => setBatchProducts(toggle(batchProducts, item.product_id))}>{item.name}</button>)}</fieldset>
        </div>
        <div className="drawer-actions"><button className="button" onClick={() => batch.current?.close()}>取消</button><button className="button primary" disabled={busy || !(batchTags.length + batchProducts.length)} onClick={() => void appendLinks()}>确认追加</button></div>
      </dialog>
      {activeClaim && <dialog ref={dialog} className="claim-drawer" aria-labelledby="drawer-title" onClose={() => setActiveClaim(null)}>
        <div className="drawer-header"><h2 id="drawer-title">{creatingClaim ? "新增文案" : "编辑文案"}</h2><button className="close-button" aria-label="关闭" onClick={() => dialog.current?.close()}>×</button></div>
        <label className="tag-editor-field"><span>文案原文</span><textarea aria-label="文案原文" value={claimText} onChange={(event) => setClaimText(event.target.value)} rows={4} placeholder="按原样录入文案" /></label>
        <div className="claim-edit-fields"><label><span>句式</span><select aria-label="句式" value={sentenceType} onChange={(event) => setSentenceType(event.target.value)}><option value="">未填写</option>{sentenceTypes.map((value) => <option key={value} value={value}>{value}</option>)}</select></label><label><span>审核状态</span><select aria-label="审核状态" value={claimStatus} onChange={(event) => setClaimStatus(event.target.value)}><option value="pending">待审核</option><option value="approved">已通过</option><option value="rejected">已拒绝</option></select></label></div>
        {tagGroups.map(({ key, label }) => <form className="tag-editor-field" key={key} onSubmit={(event) => { event.preventDefault(); addTag(key); }}>
          <label htmlFor={"tag-" + key}>{label}</label>
          <div className="tag-input-row"><input id={"tag-" + key} value={tagInput[key] ?? ""} onChange={(event) => setTagInput((current) => ({ ...current, [key]: event.target.value }))} placeholder="输入标签名" /><button className="button" disabled={!tagInput[key]?.trim()}>添加</button></div>
          <div className="tag-list">{tagDraft[key].map((name) => <button type="button" className="filter-chip" key={name} aria-label={"移除" + label + "标签 " + name} onClick={() => setTagDraft((current) => ({ ...current, [key]: current[key].filter((value) => value !== name) }))}>{name} ×</button>)}</div>
        </form>)}
        <fieldset className="product-choices"><legend>关联商品</legend>{products.map((product) => <label key={product.product_id}><input type="checkbox" checked={productDraft.includes(product.product_id)} onChange={(event) => setProductDraft((current) => event.target.checked ? [...current, product.product_id] : current.filter((id) => id !== product.product_id))} />{product.name}</label>)}</fieldset>
        <div className="drawer-actions">{!creatingClaim && <button className="button danger-button" onClick={() => void removeClaim()} disabled={busy}>删除文案</button>}<button className="button secondary" onClick={() => dialog.current?.close()}>取消</button><button className="button primary" onClick={() => void saveClaimLinks()} disabled={busy || !claimText.trim()}>{creatingClaim ? "创建文案" : "保存修改"}</button></div>
      </dialog>}
    </div>
  );
}

export default App;
