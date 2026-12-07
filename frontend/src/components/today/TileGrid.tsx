import type { ReactNode } from 'react'
import { useNavigate } from 'react-router-dom'
import { navigateSmooth } from '../../lib/navMotion'
import { useTodayTiles, type Tile } from '../../lib/tiles'
import {
  ActivityIcon, CheckIcon, ChevronRight, DropIcon, DumbbellIcon, ForkIcon, HealthIcon, InsightsIcon,
  LungsIcon, MoonIcon, MoreHIcon, RunIcon, ShoeIcon, SparkIcon, SunIcon, WindIcon,
} from '../Icons'
import { Skeleton } from '../States'
import '../../styles/tiles.css'

type IconC = (p: { size?: number; className?: string }) => ReactNode
const ICON: Record<string, IconC> = {
  sleep: MoonIcon, heart: HealthIcon, recovery: SparkIcon, runs: RunIcon, zones: ActivityIcon,
  load: InsightsIcon, activity: ShoeIcon, metabolism: SunIcon, vitals: LungsIcon, stress: WindIcon,
  weight: DumbbellIcon, food: ForkIcon, water: DropIcon, habits: CheckIcon,
}

const fmt = (v: string | number | null) =>
  v == null ? '––' : typeof v === 'number' ? (Number.isInteger(v) ? v.toLocaleString('en-GB') : v.toFixed(1)) : v

/** Seven thin bars, the last one (today) highlighted. */
function Spark({ values }: { values: Array<number | null> }) {
  const nums = values.filter((v): v is number => v != null)
  if (nums.length < 2) return null
  const max = Math.max(...nums)
  const min = Math.min(...nums)
  const span = max - min || 1
  return (
    <div className="tile-spark" aria-hidden="true">
      {values.map((v, i) => (
        <span
          key={i}
          className={`tile-bar ${i === values.length - 1 ? 'is-today' : ''} ${v == null ? 'is-empty' : ''}`}
          style={{ height: v == null ? '8%' : `${22 + ((v - min) / span) * 78}%` }}
        />
      ))}
    </div>
  )
}

function TileCard({ tile }: { tile: Tile }) {
  const navigate = useNavigate()
  const wide = tile.key === 'runs'
  const body: ReactNode = (
    <>
      <span className="tile-head">
        <span className="tile-icon" aria-hidden="true">{(() => { const I = ICON[tile.key] ?? MoreHIcon; return <I size={18} /> })()}</span>
        <span className="tile-title">{tile.title}</span>
        <ChevronRight size={16} className="muted tile-chev" />
      </span>
      <span className="tile-value">
        <b className={tile.tone ? `tone-${tile.tone}` : ''}>{fmt(tile.value)}</b>
        {tile.unit && <small>{tile.unit}</small>}
      </span>
      {tile.sub && <span className="tile-sub">{tile.sub}</span>}
      {tile.rows.length > 0 && (
        <span className="tile-rows">
          {tile.rows.map((r) => (
            <span key={r.label} className={`tile-row ${r.tone ? `tone-${r.tone}` : ''}`}>
              {r.value == null && r.tone
                ? <><span className="tile-dot" />{r.label}</>
                : <><span className="tile-row-lbl">{r.label}</span> <b>{fmt(r.value)}</b> <small>{r.unit}</small></>}
            </span>
          ))}
        </span>
      )}
      {tile.spark && <Spark values={tile.spark} />}
    </>
  )
  return (
    <button
      type="button"
      className={`card tile tile-${tile.key} ${wide ? 'tile-wide' : ''}`}
      onClick={() => navigateSmooth(navigate, tile.to, 'fwd')}
      aria-label={`${tile.title}: ${fmt(tile.value)} ${tile.unit}. ${tile.sub}`}
    >
      {body}
    </button>
  )
}

/** Today + Health in one place: every stat as a tile that opens its full page. */
export function TileGrid() {
  const tiles = useTodayTiles()
  if (tiles.isPending) {
    return <section className="tile-grid">{[0, 1, 2, 3].map((i) => <div key={i} className="card tile"><Skeleton lines={3} /></div>)}</section>
  }
  if (!tiles.data) return null
  return (
    <section className="tile-grid" aria-label="Your stats">
      {tiles.data.tiles.map((t) => <TileCard key={t.key} tile={t} />)}
      <MoreTile />
    </section>
  )
}

/** Everything else that used to be in Health: labs, reports, goals, experiments… */
function MoreTile() {
  const navigate = useNavigate()
  return (
    <button type="button" className="card tile tile-more tile-wide" onClick={() => navigateSmooth(navigate, '/health/more', 'fwd')}>
      <span className="tile-head">
        <span className="tile-icon" aria-hidden="true"><MoreHIcon size={18} /></span>
        <span className="tile-title">More health</span>
        <ChevronRight size={16} className="muted tile-chev" />
      </span>
      <span className="tile-sub">Overview, fitness, progress, blood tests, reports, goals, experiments, compare</span>
    </button>
  )
}
