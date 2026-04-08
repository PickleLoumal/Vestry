import {
  CategoryScale,
  Chart as ChartJS,
  Filler,
  Legend,
  LinearScale,
  LineElement,
  PointElement,
  Tooltip,
} from 'chart.js'
import { spendingCrosshairPlugin } from './spendingCrosshairPlugin'

/** Register once for all Line charts via react-chartjs-2. Safe to import from multiple modules. */
ChartJS.register(
  CategoryScale,
  LinearScale,
  PointElement,
  LineElement,
  Tooltip,
  Legend,
  Filler,
  spendingCrosshairPlugin
)
