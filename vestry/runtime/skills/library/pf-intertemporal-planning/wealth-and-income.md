# Wealth and income

Hall (1978), pp. 975-976. Sum the dated income expectations at the real rate;
then calculate the revision and its consumption annuity.

## Financial assets and human capital

$$
A_t=(1+r)(A_{t-1}-c_{t-1}+w_{t-1})
$$

$$
H_t=\sum_{\tau=0}^{T-t}(1+r)^{-\tau}E_tw_{t+\tau},
\qquad E_tw_t=w_t
$$

## Revision of expected earnings

$$
\eta_t=\sum_{\tau=0}^{T-t}(1+r)^{-\tau}
\left(E_tw_{t+\tau}-E_{t-1}w_{t+\tau}\right),
\qquad E_{t-1}\eta_t=0
$$

$$
H_t=(1+r)(H_{t-1}-w_{t-1})+\eta_t
$$

## Total wealth

$$
A_t+H_t=(1+r)(A_{t-1}+H_{t-1}-c_{t-1})+\eta_t
$$

## Modified annuity under certainty equivalence

Quadratic utility or small consumption innovations provide the certainty-
equivalence approximation used here. Consumption grows at $\lambda$.

$$
\alpha_t=
\left[\sum_{j=0}^{T-t}\left(\frac{\lambda}{1+r}\right)^j\right]^{-1},
\qquad \varepsilon_t=\alpha_t\eta_t
$$

Evaluate the finite sum directly. With $q=\lambda/(1+r)$ and $N=T-t+1$,
its equivalent geometric-sum calculation is:

$$
\alpha_t=
\begin{cases}
\dfrac{1-q}{1-q^N},&q\ne1,\\
\dfrac1N,&q=1.
\end{cases}
$$

The corresponding consumption level and wealth transition are:

$$
c_t=\alpha_t(A_t+H_t)
$$

$$
A_t+H_t=(1+r)(1-\alpha_{t-1})(A_{t-1}+H_{t-1})+\eta_t
$$

Consumption and wealth acquire their stochastic properties from optimization;
the wealth process is not an independently assumed starting point.
