export function ProductIllustration({ name }: { name: string }) {
  const kind = name.toLowerCase().match(/mouse|keyboard|monitor/)?.[0];
  const background = kind === "keyboard" ? "#f6e9de" : kind === "monitor" ? "#e4eafa" : "#dff2ed";
  return (
    <svg aria-hidden="true" viewBox="0 0 300 144" className="product-art" style={{ background }}>
      <ellipse cx="150" cy="119" rx={kind === "mouse" ? 45 : 77} ry="6" fill="#183247" opacity=".09" />
      {kind === "mouse" ? (
        <g transform="rotate(26 150 72)">
          <rect x="115" y="19" width="70" height="108" rx="35" fill="#19314a"/>
          <rect x="111" y="15" width="69" height="106" rx="34" fill="#537281"/>
          <rect x="111" y="15" width="64" height="101" rx="32" fill="#f9ffff"/>
          <path d="M143 15v46m-31 2q32-9 63 0" fill="none" stroke="#99b2be" strokeWidth="2"/>
          <rect x="138" y="32" width="10" height="19" rx="5" fill="#143546"/>
          <path d="M141 36v8" stroke="#97ded4" strokeWidth="2"/>
          <circle cx="143" cy="89" r="5" fill="#78b7ae"/>
        </g>
      ) : kind === "keyboard" ? (
        <g transform="translate(150 72) rotate(-10) skewX(10) translate(-150 -72)">
          <rect x="54" y="36" width="192" height="83" rx="9" fill="#172e46"/>
          <rect x="54" y="30" width="192" height="82" rx="9" fill="#3c5268"/>
          {Array.from({length:60},(_,i) => (
            <rect key={i} x={62+(i%12)*15} y={37+Math.floor(i/12)*14} width="12" height="11" rx="2" fill={i===0||i===47?"#fd9369":i%12===0||i>47?"#a4b8bd":"#f8f5ea"}/>
          ))}
          <rect x="107" y="93" width="87" height="11" rx="2" fill="#faf7ec"/>
        </g>
      ) : kind === "monitor" ? (
        <g>
          <path d="M139 91h22l3 22h18v5h-64v-5h18Z" fill="#69859e"/>
          <rect x="70" y="16" width="160" height="88" rx="6" fill="#182e47"/>
          <path d="M76 22h148v76H76Z" fill="#416db2"/>
          <path d="M76 70Q120 7 161 53T224 44V98H76Z" fill="#87d9cf"/>
          <path d="M76 88Q136 100 159 64T224 34V98H76Z" fill="#214873"/>
          <path d="M76 94Q136 90 155 75T224 68V98H76Z" fill="#117777"/>
        </g>
      ) : (
        <g stroke="#1f6465" strokeWidth="3" strokeLinejoin="round">
          <path d="M150 20l50 23v55l-50 24-50-24V43Z" fill="#fff"/>
          <path d="M100 43l50 24 50-24-50-23Z" fill="#a0dfcd"/>
          <path d="M150 67v55m-24-90 49 23v17" fill="none"/>
        </g>
      )}
    </svg>
  );
}
