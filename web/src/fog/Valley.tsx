// A layered dusk panorama. Seeded placement keeps stars and trees still across renders.
function seed(i: number) {
  return Math.abs(Math.sin(i * 239.17 + 88) * 1345) % 1;
}
const range = (n: number) => Array.from({ length: n }, (_, i) => i);
export default function Valley() {
  return (
    <svg
      className="valley"
      viewBox="0 0 1600 610"
      preserveAspectRatio="none"
      aria-hidden="true"
    >
      <defs>
        <linearGradient id="sky" x2="0" y2="1">
          {[
            "#0c0924",
            "#201451",
            "#513795",
            "#b569bc",
            "#ffb498",
            "#68489c",
          ].map((c, i) => (
            <stop key={c} offset={i / 5} stopColor={c} />
          ))}
        </linearGradient>
        <radialGradient id="halo">
          <stop stopColor="#fff7da" />
          <stop offset=".25" stopColor="#fff1d2" stopOpacity=".42" />
          <stop offset="1" stopColor="#ffb7da" stopOpacity="0" />
        </radialGradient>
        <linearGradient id="beam">
          <stop stopColor="#fff2bb" />
          <stop offset="1" stopColor="#fff" stopOpacity="0" />
        </linearGradient>
        <path
          id="fir"
          d="M0 0l-6 19 3-1-7 13 5-2-9 17 12-4v10h4V42l12 4-9-17 5 2-7-13 3 1Z"
        />
        <g id="car">
          <rect
            width="141"
            height="30"
            rx="5"
            fill="#211638"
            stroke="#fac4cf"
          />
          <path d="M0 20h141v5H0" fill="#cd6688" />
          <path d="M0 5h141" stroke="#91749d" />
          {range(10).map((i) => (
            <rect
              key={i}
              x={8 + i * 13}
              y="9"
              width="9"
              height="8"
              rx="1.6"
              fill={i % 3 ? "#ffdb8b" : "#ffa957"}
            />
          ))}
          <path d="M10 31h21m80 0h21" stroke="#17122f" strokeWidth="5" />
        </g>
      </defs>
      <rect width="1600" height="610" fill="url(#sky)" />
      {range(230).map((i) => (
        <circle
          key={i}
          cx={seed(i) * 1600}
          cy={seed(i + 300) * 347}
          r={seed(i + 600) * 1.3}
          opacity=".72"
          fill="white"
        />
      ))}
      <circle cx="1370" cy="202" r="158" fill="url(#halo)" />
      <circle cx="1370" cy="202" r="40" fill="#fff2db" />
      {[145, 175, 270, 292, 320, 420].map((y, i) => (
        <path
          key={y}
          d={`M${i % 2 ? 1220 : -70} ${y} q130 -3 165 -10t95 2l172 7Z`}
          fill="#ffd2ed"
          opacity=".16"
        />
      ))}
      {["#93599f", "#694597", "#493581", "#2e225e", "#19153e"].map((c, j) => {
        const h = (x: number) =>
          408 +
          j * 32 -
          Math.pow(Math.abs(x - 800) / 800, 1.7) * 175 +
          Math.sin(x / 68 + j * 4) * 31 +
          Math.cos(x / 37 + j) * 10 +
          seed(x + j) * 6;
        return (
          <g key={c} fill={c}>
            <path
              d={
                "M0 610 " +
                range(401)
                  .map((i) => "L" + i * 4 + " " + h(i * 4))
                  .join(" ") +
                "V610Z"
              }
            />
            {j > 1 &&
              range(270).map((i) => {
                const x = i * 6,
                  s = ((0.09 + seed(i + j) * 0.45) * (j - 1)) / 2;
                return (
                  <use
                    key={x}
                    href="#fir"
                    transform={`translate(${x} ${h(x) - 30 * s}) scale(${s})`}
                  />
                );
              })}
            {j === 3 &&
              range(135).map((i) => (
                <circle
                  key={i}
                  cx={300 + seed(i) * 1040}
                  cy={h(300 + seed(i) * 1040) + seed(i + 44) * 26}
                  r="1.5"
                  fill="#ffcf91"
                />
              ))}
          </g>
        );
      })}
      <g fill="#120e2a">
        <path d="M0 502H1600V524H0Z" />
        {range(13).map((i) => (
          <path
            key={i}
            transform={`translate(${i * 130} 522)`}
            d="M0 0v100h9V70a56 56 0 0 1 112 0v30h10V0Z"
          />
        ))}
      </g>
      <path d="M0 503H1600" stroke="#eba9ac" strokeWidth="2" />
      <g className="express" transform="translate(0 468)">
        {range(9).map((i) => (
          <use href="#car" x={907 - 145 * i} key={i} />
        ))}
        <path
          d="M1050 0h54q20 1 46 22q7 8-3 9h-97Z"
          fill="#282043"
          stroke="#ffd1c9"
        />
        <path d="M1051 20h88l10 5h-98" fill="#ec7482" />
        <path
          d="M1105 5h13l15 11h-20Z M1060 8h10v9h-10Z M1077 8h10v9h-10Z"
          fill="#ffdc96"
        />
        <path d="M1147 22l175-30v45Z" fill="url(#beam)" opacity=".62" />
        <circle cx="1149" cy="22" r="32" fill="url(#halo)" />
        <circle cx="1149" cy="22" r="4" fill="white" />
      </g>
      {range(100).map((i) => {
        const x = i < 50 ? i * 9 : 1600 - (i - 50) * 9;
        const s = seed(i) * 2 + 0.5;
        return (
          <use
            key={i}
            href="#fir"
            fill="#0d0b23"
            transform={`translate(${x} ${453 + Math.min(x, 1600 - x) * 0.42 - s * 42}) scale(${s})`}
          />
        );
      })}
    </svg>
  );
}
