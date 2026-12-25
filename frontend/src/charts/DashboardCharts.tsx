import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Line,
  LineChart,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import type { DashboardSummary } from '../types/fraud';

const TOOLTIP_STYLE = {
  backgroundColor: '#0F172A',
  border: '1px solid #334155',
  borderRadius: '8px',
  fontSize: '12px',
  color: '#E2E8F0',
};

const DECISION_COLORS: Record<string, string> = {
  APPROVE: '#10B981',
  CHALLENGE: '#F59E0B',
  BLOCK: '#EF4444',
};

export function VolumeOverTimeChart({ data }: { data: DashboardSummary['volume_over_time'] }) {
  return (
    <ResponsiveContainer width="100%" height={260}>
      <AreaChart data={data} margin={{ top: 10, right: 16, left: -12, bottom: 0 }}>
        <defs>
          <linearGradient id="gradLegit" x1="0" y1="0" x2="0" y2="1">
            <stop offset="5%" stopColor="#0EA5E9" stopOpacity={0.32} />
            <stop offset="95%" stopColor="#0EA5E9" stopOpacity={0.02} />
          </linearGradient>
          <linearGradient id="gradSusp" x1="0" y1="0" x2="0" y2="1">
            <stop offset="5%" stopColor="#EF4444" stopOpacity={0.40} />
            <stop offset="95%" stopColor="#EF4444" stopOpacity={0.02} />
          </linearGradient>
        </defs>
        <CartesianGrid strokeDasharray="3 3" stroke="#1E293B" />
        <XAxis dataKey="time" stroke="#64748B" tick={{ fontSize: 11 }} />
        <YAxis stroke="#64748B" tick={{ fontSize: 11 }} allowDecimals={false} />
        <Tooltip contentStyle={TOOLTIP_STYLE} />
        <Legend wrapperStyle={{ fontSize: '11px' }} />
        <Area type="monotone" dataKey="legitimate" name="Legitimate (Approve)" stroke="#0EA5E9" fill="url(#gradLegit)" strokeWidth={2} />
        <Area type="monotone" dataKey="suspicious" name="Suspicious (Challenge/Block)" stroke="#EF4444" fill="url(#gradSusp)" strokeWidth={2} />
      </AreaChart>
    </ResponsiveContainer>
  );
}

export function DecisionDonutChart({ data }: { data: DashboardSummary['decision_distribution'] }) {
  const total = data.reduce((sum, d) => sum + d.value, 0);
  return (
    <div className="relative h-[260px]">
      <ResponsiveContainer width="100%" height="100%">
        <PieChart>
          <Pie
            data={data}
            dataKey="value"
            nameKey="name"
            cx="50%"
            cy="50%"
            innerRadius={64}
            outerRadius={92}
            paddingAngle={3}
            stroke="none"
          >
            {data.map((entry) => (
              <Cell key={entry.name} fill={DECISION_COLORS[entry.name] || '#64748B'} />
            ))}
          </Pie>
          <Tooltip contentStyle={TOOLTIP_STYLE} />
          <Legend wrapperStyle={{ fontSize: '11px' }} />
        </PieChart>
      </ResponsiveContainer>
      <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center pb-5">
        <span className="text-xl font-mono font-semibold text-slate-100">{total.toLocaleString()}</span>
        <span className="text-[10px] uppercase tracking-wider text-slate-400">Scored</span>
      </div>
    </div>
  );
}

export function FraudByCityChart({ data }: { data: DashboardSummary['fraud_by_city'] }) {
  return (
    <ResponsiveContainer width="100%" height={260}>
      <BarChart data={data} margin={{ top: 10, right: 16, left: -12, bottom: 0 }}>
        <CartesianGrid strokeDasharray="3 3" stroke="#1E293B" />
        <XAxis dataKey="city" stroke="#64748B" tick={{ fontSize: 11 }} />
        <YAxis stroke="#64748B" tick={{ fontSize: 11 }} allowDecimals={false} />
        <Tooltip contentStyle={TOOLTIP_STYLE} />
        <Legend wrapperStyle={{ fontSize: '11px' }} />
        <Bar dataKey="legitimate" name="Approved" stackId="a" fill="#1E3A5F" radius={[0, 0, 0, 0]} />
        <Bar dataKey="flagged" name="Flagged (Challenge/Block)" stackId="a" fill="#F59E0B" radius={[4, 4, 0, 0]} />
      </BarChart>
    </ResponsiveContainer>
  );
}

export function AmountDistributionChart({ data }: { data: DashboardSummary['amount_distribution'] }) {
  return (
    <ResponsiveContainer width="100%" height={260}>
      <BarChart data={data} margin={{ top: 10, right: 16, left: -12, bottom: 0 }}>
        <CartesianGrid strokeDasharray="3 3" stroke="#1E293B" />
        <XAxis dataKey="bucket" stroke="#64748B" tick={{ fontSize: 11 }} />
        <YAxis stroke="#64748B" tick={{ fontSize: 11 }} allowDecimals={false} />
        <Tooltip contentStyle={TOOLTIP_STYLE} />
        <Legend wrapperStyle={{ fontSize: '11px' }} />
        <Bar dataKey="legitimate" name="Approved" fill="#10B981" radius={[3, 3, 0, 0]} />
        <Bar dataKey="flagged" name="Flagged" fill="#EF4444" radius={[3, 3, 0, 0]} />
      </BarChart>
    </ResponsiveContainer>
  );
}

export function CurveLineChart({
  data,
  xLabel,
  yLabel,
  color,
}: {
  data: Array<{ x: number; y: number }>;
  xLabel: string;
  yLabel: string;
  color: string;
}) {
  return (
    <ResponsiveContainer width="100%" height={240}>
      <LineChart data={data} margin={{ top: 10, right: 16, left: -8, bottom: 14 }}>
        <CartesianGrid strokeDasharray="3 3" stroke="#1E293B" />
        <XAxis
          dataKey="x"
          type="number"
          domain={[0, 1]}
          stroke="#64748B"
          tick={{ fontSize: 11 }}
          label={{ value: xLabel, position: 'insideBottom', offset: -8, fill: '#94A3B8', fontSize: 11 }}
        />
        <YAxis
          domain={[0, 1]}
          stroke="#64748B"
          tick={{ fontSize: 11 }}
          label={{ value: yLabel, angle: -90, position: 'insideLeft', offset: 14, fill: '#94A3B8', fontSize: 11 }}
        />
        <Tooltip contentStyle={TOOLTIP_STYLE} />
        <Line type="monotone" dataKey="y" stroke={color} strokeWidth={2.2} dot={false} />
      </LineChart>
    </ResponsiveContainer>
  );
}
