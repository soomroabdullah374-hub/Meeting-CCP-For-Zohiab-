import {
  CaptureUpdateAction,
  convertToExcalidrawElements,
  ExcalidrawApp,
  exportToBlob,
  getCommonBounds,
  newElementWith,
  serializeAsJSON,
} from "@jitsi/excalidraw";
import "@jitsi/excalidraw/index.css";
import { parseMermaidToExcalidraw } from "@excalidraw/mermaid-to-excalidraw";
import { createRoot } from "react-dom/client";
import { above, columns, nextSticky, rows, toTheRight, type Box } from "./layout.ts";

type Element = any;
interface Item extends Box {
  id: string;
  kind: string;
  text: string;
  by: "ccp" | "person";
  elements: Element[];
}
type Args = Record<string, any>;

const COLORS: Record<string, string> = { yellow: "#ffe08a", blue: "#c9c7e8", green: "#d5f0d2", pink: "#ffcfdc" };
const INK = "#474150";

export interface Collaboration {
  collabServerUrl: string;
  collabDetails: { roomId: string; roomKey: string };
}

export class Board {
  private api: any;
  private collab: any;
  private timer = 0;

  constructor(
    private name: string,
    private onChange: (items: object[]) => void,
  ) {}

  get mounted(): boolean {
    return Boolean(this.api);
  }

  async mount(room: Collaboration): Promise<void> {
    (window as any).EXCALIDRAW_ASSET_PATH = "/";
    const ready = new Promise<void>((resolve) => {
      const check = () => this.api && this.collab && resolve();
      createRoot(document.getElementById("board")!).render(
        <ExcalidrawApp
          {...({
            collabServerUrl: room.collabServerUrl,
            collabDetails: room.collabDetails,
            excalidraw: { isCollaborating: true, langCode: "en", theme: "light" },
            getExcalidrawAPI: (api: any) => ((this.api = api), check()),
            getCollabAPI: (collab: any) => ((this.collab = collab), check()),
          } as any)}
        />,
      );
    });
    await ready;
    for (let i = 0; i < 100 && !this.collab.isCollaborating(); i++) await sleep(100);
    this.collab.setUsername(this.name);
    // Give someone who is already in the room time to send us the scene.
    await sleep(1500);
    this.api.onChange(() => {
      window.clearTimeout(this.timer);
      this.timer = window.setTimeout(() => this.report(), 400);
    });
    this.report();
  }

  private report(): void {
    this.onChange(this.items().map(({ id, kind, text, by }) => ({ id, kind, text, by })));
  }

  /** Everything on the board. Shapes that belong together count as one item. */
  private items(): Item[] {
    const groups = new Map<string, Element[]>();
    for (const element of this.api.getSceneElements()) {
      const mine = element.customData?.by === "ccp";
      const key = mine ? element.customData.id : (element.containerId ?? element.id);
      groups.set(key, [...(groups.get(key) ?? []), element]);
    }
    return [...groups].map(([id, elements]) => {
      const [x1, y1, x2, y2] = getCommonBounds(elements);
      const mine = elements[0].customData?.by === "ccp";
      return {
        id,
        kind: mine ? elements[0].customData.kind : elements[0].type,
        text: elements.map((e) => e.text ?? "").filter(Boolean).join(" ").slice(0, 200),
        by: mine ? "ccp" : "person",
        elements,
        x: x1,
        y: y1,
        width: x2 - x1,
        height: y2 - y1,
      };
    });
  }

  private commit(changed: Element[]): void {
    const byId = new Map(changed.map((e) => [e.id, e]));
    const old = this.api.getSceneElementsIncludingDeleted().map((e: Element) => {
      const update = byId.get(e.id);
      byId.delete(e.id);
      return update ?? e;
    });
    this.api.updateScene({ elements: [...old, ...byId.values()], captureUpdate: CaptureUpdateAction.IMMEDIATELY });
    this.collab.syncElements(this.api.getSceneElementsIncludingDeleted());
    this.report();
  }

  private make(skeleton: any[], kind: string, at?: { x: number; y: number }): { id: string; elements: Element[] } {
    const id = `ccp-${crypto.randomUUID().slice(0, 8)}`;
    let elements: Element[] = convertToExcalidrawElements(skeleton as any);
    if (at) {
      const [x, y] = getCommonBounds(elements);
      elements = elements.map((e) => ({ ...e, x: e.x + at.x - x, y: e.y + at.y - y }));
    }
    return { id, elements: elements.map((e) => ({ ...e, customData: { by: "ccp", id, kind } })) };
  }

  private sticky(text: string, author: string, color = "yellow") {
    const label = author ? `${text}\n— ${author}` : text;
    const lines = label.split("\n").reduce((n, line) => n + Math.ceil(line.length / 20), 0);
    return {
      type: "rectangle",
      x: 0,
      y: 0,
      width: 220,
      height: Math.max(110, lines * 25 + 30),
      backgroundColor: COLORS[color] ?? COLORS.yellow,
      strokeColor: INK,
      fillStyle: "solid",
      roughness: 0,
      strokeWidth: 1,
      label: { text: label, fontSize: 18, strokeColor: INK },
    };
  }

  private async diagram(source: string, title: string) {
    const { elements } = await parseMermaidToExcalidraw(source, { themeVariables: { fontSize: "18px" } });
    if (!elements.length) throw new Error("the diagram was empty");
    const drawing = convertToExcalidrawElements(elements as any);
    const [x, y] = getCommonBounds(drawing);
    const heading = convertToExcalidrawElements([
      { type: "text", x, y: y - 50, text: title, fontSize: 28, strokeColor: INK },
    ] as any);
    const at = toTheRight(this.items());
    const id = `ccp-${crypto.randomUUID().slice(0, 8)}`;
    const all = [...heading, ...drawing];
    const [left, top] = getCommonBounds(all);
    this.commit(
      all.map((e: Element) => ({
        ...e,
        x: e.x + at.x - left,
        y: e.y + at.y - top,
        customData: { by: "ccp", id, kind: "diagram" },
      })),
    );
    return { id };
  }

  private moved(item: Item, to: { x: number; y: number }): Element[] {
    return item.elements.map((e) => newElementWith(e, { x: e.x + to.x - item.x, y: e.y + to.y - item.y } as any));
  }

  private chosen(ids: string[], confirmed: boolean): Item[] {
    const items = this.items().filter((item) => ids.includes(item.id));
    // Checked here as well as in Python: people's items change only after the host's yes.
    if (!confirmed && items.some((item) => item.by !== "ccp")) throw new Error("a person made this item");
    return items;
  }

  async run(op: string, args: Args): Promise<object> {
    const items = this.items();
    switch (op) {
      case "diagram":
        return this.diagram(String(args.mermaid), String(args.title));
      case "sticky": {
        const shape = this.sticky(String(args.text), String(args.author ?? ""));
        const stickies = items.filter((i) => i.by === "ccp" && i.kind === "sticky");
        const { id, elements } = this.make([shape], "sticky", nextSticky(items, stickies, shape));
        this.commit(elements);
        return { id };
      }
      case "heading": {
        const at = above(items, 45);
        const text = { type: "text", x: 0, y: 0, text: String(args.text), fontSize: 36, strokeColor: INK };
        const { id, elements } = this.make([text], "heading", at);
        this.commit(elements);
        return { id };
      }
      case "group": {
        const groups = (args.groups as { name: string; ids: string[] }[]).map((group) => ({
          name: group.name,
          items: items.filter((i) => i.by === "ccp" && i.kind === "sticky" && group.ids.includes(i.id)),
        }));
        const moving = new Set(groups.flatMap((g) => g.items.map((i) => i.id)));
        const oldNames = items.filter((i) => i.by === "ccp" && i.kind === "group");
        const staying = items.filter((i) => !moving.has(i.id) && !oldNames.includes(i));
        const plan = columns(toTheRight(staying), groups.map((g) => g.items), 40);
        this.commit([
          ...oldNames.flatMap((i) => i.elements.map((e) => newElementWith(e, { isDeleted: true } as any))),
          ...groups.flatMap((group, g) => [
            ...this.make(
              [{ type: "text", x: 0, y: 0, text: group.name, fontSize: 24, strokeColor: INK }],
              "group",
              plan[g].heading,
            ).elements,
            ...group.items.flatMap((item, i) => this.moved(item, plan[g].spots[i])),
          ]),
        ]);
        return { changed: moving.size };
      }
      case "edit": {
        const change = args.change as { text?: string; color?: string; dx?: number; dy?: number };
        const picked = this.chosen(args.ids, args.confirmed);
        this.commit(
          picked.flatMap((item) =>
            item.elements.map((e) => {
              const update: Args = { x: e.x + (Number(change.dx) || 0), y: e.y + (Number(change.dy) || 0) };
              if (change.color && COLORS[change.color] && e.type !== "text") {
                update.backgroundColor = COLORS[change.color];
              }
              if (change.text && e.type === "text" && picked.length === 1 && item.kind !== "diagram") {
                update.text = update.originalText = change.text;
              }
              return newElementWith(e, update as any);
            }),
          ),
        );
        return { changed: picked.length };
      }
      case "remove": {
        const picked = this.chosen(args.ids, args.confirmed);
        this.commit(picked.flatMap((i) => i.elements.map((e) => newElementWith(e, { isDeleted: true } as any))));
        return { changed: picked.length };
      }
      case "tidy": {
        const mine = items.filter((i) => i.by === "ccp").sort((a, b) => a.y - b.y || a.x - b.x);
        const plan = rows(toTheRight(items.filter((i) => i.by !== "ccp")), mine);
        this.commit(mine.flatMap((item, i) => this.moved(item, plan[i])));
        return { changed: mine.length };
      }
      case "list":
        return { items: items.map(({ id, kind, text, by }) => ({ id, kind, text, by })) };
      case "export":
        return this.export();
      default:
        throw new Error("unknown board operation");
    }
  }

  private async export(): Promise<object> {
    const elements = this.api.getSceneElements();
    const appState = this.api.getAppState();
    const files = this.api.getFiles();
    const scene = JSON.parse(serializeAsJSON(elements, appState, files, "local"));
    if (!elements.length) return { scene, image: "" };
    try {
      const blob = await exportToBlob({
        elements,
        files,
        mimeType: "image/png",
        maxWidthOrHeight: 2000,
        appState: { exportBackground: true, viewBackgroundColor: "#ffffff" },
      } as any);
      const image = await new Promise<string>((resolve) => {
        const reader = new FileReader();
        reader.onload = () => resolve(String(reader.result));
        reader.readAsDataURL(blob);
      });
      return { scene, image };
    } catch (error) {
      console.warn("PNG export failed", error);
      return { scene, image: "" };
    }
  }
}

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));
