import { useId, useState } from "react";
import { MapPin, Route } from "lucide-react";
import "./stationPicker.css";

export type Directory = Record<
  string,
  {
    name: string;
    city: string;
    district: string;
    state: string;
    method: string;
  }
>;
type Props = {
  label: string;
  value: string;
  change: (v: string) => void;
  names: Record<string, string>;
  stations: Directory;
  recent: string[];
};
export default function StationPicker({
  label,
  value,
  change,
  names,
  stations,
  recent,
}: Props) {
  const id = useId();
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState(false);
  const [active, setActive] = useState(-1);
  const code = value.trim().toUpperCase();
  const query = editing ? code.toLowerCase() : "";
  const keys = Object.keys(stations);
  const available = keys.length ? keys : Object.keys(names);
  const options = query
    ? available
        .map((k) => {
          const n = (names[k] || "").toLowerCase();
          const c = k.toLowerCase();
          const area = [
            stations[k]?.city,
            stations[k]?.district,
            stations[k]?.state,
          ]
            .join(" ")
            .toLowerCase();
          const score =
            c === query
              ? 0
              : n === query
                ? 1
                : n.startsWith(query)
                  ? 2
                  : c.startsWith(query)
                    ? 3
                    : n.includes(query)
                      ? 4
                      : area.includes(query)
                        ? 5
                        : 9;
          return { k, score };
        })
        .filter((x) => x.score < 9)
        .sort((a, b) => a.score - b.score)
        .slice(0, 8)
        .map((x) => x.k)
    : [...new Set([...recent, code, "BZA", "OGL", "MAS", "NLR", "NDLS", "ERS"])]
        .filter((k) => available.includes(k))
        .slice(0, 6);
  function choose(k: string) {
    change(k);
    setEditing(false);
    setOpen(false);
    setActive(-1);
  }
  function move(index: number) {
    setActive(index);
    document
      .getElementById(id + "-" + index)
      ?.scrollIntoView({ block: "nearest" });
  }
  return (
    <div className="sp-field">
      <label htmlFor={id}>
        <span>
          {label === "Change at" ? <Route size={16} /> : <MapPin size={16} />}
          {label}
        </span>
      </label>
      <input
        id={id}
        role="combobox"
        autoComplete="off"
        aria-autocomplete="list"
        aria-expanded={open}
        aria-controls={id + "-list"}
        aria-activedescendant={
          open && active >= 0 ? id + "-" + active : undefined
        }
        required
        value={value}
        placeholder="Name or code"
        onFocus={(e) => {
          e.target.select();
          setOpen(true);
          setEditing(false);
          setActive(-1);
        }}
        onClick={() => setOpen(true)}
        onBlur={() => {
          setOpen(false);
          setActive(-1);
        }}
        onChange={(e) => {
          change(e.target.value);
          setEditing(true);
          setOpen(true);
          setActive(-1);
        }}
        onKeyDown={(e) => {
          if (e.key === "Escape") {
            setOpen(false);
            return;
          }
          if (["ArrowDown", "ArrowUp"].includes(e.key) && options.length) {
            e.preventDefault();
            setOpen(true);
            move(
              e.key === "ArrowDown"
                ? (active + 1) % options.length
                : active <= 0
                  ? options.length - 1
                  : active - 1,
            );
          } else if (
            e.key === "Enter" &&
            open &&
            options.length &&
            (active >= 0 || query)
          ) {
            e.preventDefault();
            choose(options[active < 0 ? 0 : active]!);
          }
        }}
      />
      <small title={names[code]}>
        {names[code] ||
          (stations[code] ? "Station code" : "Type a name or code")}
      </small>
      <div
        className="sp-menu"
        hidden={!open}
        id={id + "-list"}
        role="listbox"
        aria-label={label + " stations"}
      >
        {!options.length && (
          <div className="sp-empty">No matches. Try the station code.</div>
        )}
        {options.map((k, i) => (
          <div
            key={k}
            id={id + "-" + i}
            role="option"
            aria-selected={i === active}
            onMouseDown={(e) => e.preventDefault()}
            onClick={() => choose(k)}
          >
            <div>
              <b>{names[k] || k}</b>
              <small>
                {[
                  !query && recent.includes(k) ? "Recent" : "",
                  stations[k]?.district,
                  stations[k]?.state,
                  stations[k]?.method === "label" ? "Alternate label" : "",
                ]
                  .filter(Boolean)
                  .join(" · ") || "Station code"}
              </small>
            </div>
            <strong>{k}</strong>
          </div>
        ))}
      </div>
    </div>
  );
}
