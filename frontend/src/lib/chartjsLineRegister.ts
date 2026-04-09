import {
  BarElement,
  CategoryScale,
  Chart as ChartJS,
  Filler,
  Legend,
  LineElement,
  LinearScale,
  PointElement,
  Tooltip,
} from 'chart.js'
import { spendingCrosshairPlugin } from './spendingCrosshairPlugin'

/** Register once for Line/Bar charts via react-chartjs-2. Safe to import from multiple modules. */
ChartJS.register(
  CategoryScale,
  LinearScale,
  PointElement,
  LineElement,
  BarElement,
  Tooltip,
  Legend,
  Filler,
  spendingCrosshairPlugin
)
