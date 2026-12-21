function Block({
  x,
  y,
  r,
  height,
  shade = false,
}: {
  x: number
  y: number
  r: number
  height: number
  shade?: boolean
}) {
  const d = r / 2
  return (
    <g transform={`translate(${x} ${y})`} stroke="#8bdfc8" strokeWidth="1.1" strokeLinejoin="round">
      <polygon
        fill={shade ? '#18554d' : '#287568'}
        points={`-${r},0 0,${d} 0,${d + height} -${r},${height}`}
      />
      <polygon fill="#103e39" points={`0,${d} ${r},0 ${r},${height} 0,${d + height}`} />
      <polygon fill={shade ? '#28675c' : '#80d5bb'} points={`0,-${d} ${r},0 0,${d} -${r},0`} />
    </g>
  )
}

function Tower({ x, y, scale }: { x: number; y: number; scale: number }) {
  const edge = [-36, -12, 12, 36]
  return (
    <g transform={`translate(${x} ${y}) scale(${scale})`}>
      <Block x={0} y={102} r={81} height={13} shade />
      <Block x={0} y={2} r={72} height={106} />
      {[0, 1, 2, 3, 4].map((i) => (
        <path
          key={i}
          d={`M-72 ${29 + i * 16}l72 36 72-36`}
          fill="none"
          stroke="#75c6ae"
          opacity=".32"
        />
      ))}
      {[-1, 1].map((side) => (
        <g key={side} transform={`scale(${side} 1)`}>
          {[17, 42].map((a) => (
            <path
              key={a}
              d={`M${a} ${63 - a / 2}v23l10 -5V${58 - a / 2}q-5 -6 -10 5Z`}
              fill="#092d29"
              stroke="#75c6ae"
              strokeWidth="1.5"
            />
          ))}
        </g>
      ))}
      <Block x={0} y={1} r={81} height={13} />
      <Block x={0} y={0} r={56} height={2} shade />
      {edge.map((t) => (
        <Block key={t} x={t - 36} y={(-36 - t) / 2 - 17} r={13} height={17} />
      ))}
      {edge.slice(1).map((t) => (
        <Block key={t} x={t + 36} y={(t - 36) / 2 - 17} r={13} height={17} />
      ))}
      {edge.slice(1).map((t) => (
        <Block key={t} x={t - 36} y={(t + 36) / 2 - 17} r={13} height={17} />
      ))}
      {edge.slice(1, -1).map((t) => (
        <Block key={t} x={t + 36} y={(36 - t) / 2 - 17} r={13} height={17} />
      ))}
    </g>
  )
}

export function Fortress() {
  return (
    <svg className="fortress" viewBox="0 0 680 360" fill="none" aria-hidden="true">
      <defs>
        <pattern id="grid" width="66" height="33" patternUnits="userSpaceOnUse">
          <path d="m0 0 66 33m0-33L0 33" stroke="#86bfb1" strokeWidth=".6" opacity=".3" />
        </pattern>
        <linearGradient id="fade" x2="0" y2="1">
          <stop stopColor="#fff" stopOpacity="0" />
          <stop offset=".45" stopColor="#fff" />
          <stop offset="1" stopColor="#fff" stopOpacity=".4" />
        </linearGradient>
        <mask id="sky">
          <rect width="680" height="360" fill="url(#fade)" />
        </mask>
      </defs>
      <rect width="680" height="360" fill="url(#grid)" mask="url(#sky)" />
      <g transform="translate(340 221)">
        {[188, 214, 260].map((r, i) => (
          <path
            key={i}
            d={`M0 ${-r / 2} ${r} 0 0 ${r / 2} ${-r} 0Z`}
            stroke="#6bd4b4"
            strokeOpacity={0.65 - i * 0.17}
            strokeDasharray={i === 2 ? '5 7' : undefined}
          />
        ))}
        <Block x={0} y={-3} r={163} height={14} shade />
        <Block x={0} y={-13} r={155} height={10} shade />
        <Block x={0} y={-26} r={141} height={15} />
        <Tower x={0} y={-135} scale={0.97} />
        <path d="M-4-140v-70" stroke="#b3f1d6" strokeWidth="3" />
        <path
          d="M-3-209c27-16 37 14 69-2l-11 15 11 12c-30 14-41-12-69 2Z"
          fill="#d1ff8d"
          stroke="#ddffae"
        />
        <Tower x={-91} y={-71} scale={0.48} />
        <Tower x={91} y={-71} scale={0.48} />
        <Block x={-42} y={-47} r={44} height={38} />
        <Block x={42} y={-47} r={44} height={38} />
        <Tower x={0} y={-41} scale={0.56} />
        <path d="M-22 21v-17q0-15 14-6v30Z" fill="#092d29" stroke="#97e0cb" />
        <path d="M-23 20l-49 24 16 8 49-24Z" fill="#306759" stroke="#9ae6cf" />
        {Array.from({ length: 6 }, (_, i) => (
          <path key={i} d={`M${-27 - 8 * i} ${22 + 4 * i}l16 8`} stroke="#9ae6cf" />
        ))}
      </g>
      <g stroke="#e99570" strokeWidth="1.8" strokeDasharray="6 6">
        <path d="M25 175 103 214 164 184 203 203" />
        <path d="M673 275 597 237 536 268 487 243" />
        <path d="M474 79 553 119 488 151" />
      </g>
      {[
        [103, 214],
        [203, 203],
        [597, 237],
        [487, 243],
        [553, 119],
        [488, 151],
      ].map(([x, y]) => (
        <g key={x}>
          <circle cx={x} cy={y} r="9" stroke="#ec9574" opacity=".4" />
          <circle cx={x} cy={y} r="4" fill="#ffae83" />
        </g>
      ))}
    </svg>
  )
}
