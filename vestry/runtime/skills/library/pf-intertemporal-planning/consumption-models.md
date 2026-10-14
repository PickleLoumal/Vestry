# Consumption models

Hall (1978), pp. 974-976; proofs on pp. 986-987. Equations use the paper's
notation. Prose is a condensed paraphrase.

## Objective and resource constraint

$E_t$ conditions on information at $t$; $T$ is the final period; $c_t$ is
consumption, $w_t$ earnings, and $A_t$ assets excluding human capital.
$u$ is strictly concave; $r\geq\delta$ is known and constant. Earnings supply
the uncertainty and current earnings are known when consumption is chosen.

$$
\max E_t\sum_{\tau=0}^{T-t}(1+\delta)^{-\tau}u(c_{t+\tau})
$$

$$
\sum_{\tau=0}^{T-t}(1+r)^{-\tau}
\left(c_{t+\tau}-w_{t+\tau}\right)=A_t
$$

$$
A_{t+1}=(1+r)(A_t+w_t-c_t)
$$

## Euler condition and its proof

Shift $x$ into current consumption and subtract $(1+r)x$ next period.
The resource constraint is unchanged. The first-order condition at $x=0$ gives:

$$
u'(c_t)=(1+\delta)^{-1}(1+r)E_tu'(c_{t+1})
$$

$$
E_tu'(c_{t+1})=\gamma u'(c_t),
\qquad \gamma=\frac{1+\delta}{1+r}
$$

## Corollaries 1-2: conditional expectation and innovation

Current consumption suffices for predicting expected next-period marginal utility.

$$
u'(c_{t+1})=\gamma u'(c_t)+\varepsilon_{t+1},
\qquad E_t\varepsilon_{t+1}=0
$$

## Corollary 3: quadratic utility

$$
u(c)=-\frac12(\bar c-c)^2,
\qquad u'(c)=\bar c-c
$$

$$
c_{t+1}=\beta_0+\gamma c_t-\varepsilon_{t+1},
\qquad \beta_0=\frac{\bar c(r-\delta)}{1+r}
$$

$$
E_tc_{t+1}=\beta_0+\gamma c_t
$$

## Corollary 4: constant elasticity of substitution

$$
u(c)=c^{(\sigma-1)/\sigma}
$$

The constant in marginal utility is absorbed into the innovation.

$$
c_{t+1}^{-1/\sigma}=\gamma c_t^{-1/\sigma}+\varepsilon_{t+1}
$$

$$
E_t\!\left[c_{t+1}^{-1/\sigma}\right]
=\gamma c_t^{-1/\sigma}
$$

Compute the transformed consumption and its conditional expectation; invert a
realized transformed value to recover consumption:

$$
c_{t+1}=
\left(\gamma c_t^{-1/\sigma}+\varepsilon_{t+1}\right)^{-\sigma}
$$

## Corollary 5: small-change approximation

For small marginal-utility changes and $r$ close to $\delta$:

$$
\lambda_t=
\left(\frac{1+\delta}{1+r}\right)^{u'(c_t)/(c_tu''(c_t))}
$$

$$
c_{t+1}=\lambda_tc_t+
\frac{\varepsilon_{t+1}}{u''(c_t)}+
\text{higher-order terms}
$$

Absorbing $1/u''(c_t)$ into the innovation and approximating $\lambda_t$ by
$\lambda$ yields the consumption equation used in the paper:

$$
c_t=\lambda c_{t-1}+\varepsilon_t,
\qquad E_{t-1}\varepsilon_t=0
$$

Known changes in real rates modify the trend. Uncertain real rates fall outside
this theorem's specification (p. 976).
