# Empirical models and calculations

Hall (1978), Sections II-VIII, pp. 976-986. Equations describe the paper's
conditional-expectation tests. Matrix expressions spell out their OLS/F-test
computation; geometric-sum and polynomial expressions are equivalent calculation
forms, not additional economic models.

## Liquidity-constrained alternative

The income-consuming group earns share $\mu$; the other group follows the
consumption equation. Disposable income follows the second-order process:

$$
c_t=c'_t+c''_t,
\qquad c'_t=\mu y_t,
\qquad c''_t=\lambda c''_{t-1}+\varepsilon_t
$$

$$
E_{t-1}y_t=\rho_1y_{t-1}+\rho_2y_{t-2}
$$

$$
E(c_t\mid c_{t-1},y_{t-1},y_{t-2})
=\lambda c_{t-1}
+\mu(\rho_1-\lambda)y_{t-1}
+\mu\rho_2y_{t-2}
$$

## Koyck and general distributed lags

$$
c_t=a\sum_{j=0}^{\infty}\beta^jy_{t-j}
=\beta c_{t-1}+ay_t
$$

$$
E(c_t\mid c_{t-1},y_{t-1},y_{t-2})
=\beta c_{t-1}+a\rho_1y_{t-1}+a\rho_2y_{t-2}
$$

The general distributed-lag representation is:

$$
c_t=\sum_{j\geq0}b_jy_{t-j}
$$

## Data construction

The paper uses quarterly U.S. data, 1948-1977: per-capita real nondurable/service
consumption, real disposable income, and the deflated per-capita S&P stock index.

$$
c_t=\frac{C_t^{\text{nondurables+services, 1972 dollars}}}{\mathrm{Population}_t},
\qquad y_t=\frac{Y_t^{\text{disposable, nominal}}}
{P_t^{\text{nondurables+services}}\,\mathrm{Population}_t},
\qquad s_t=\frac{\mathrm{SP}_t}
{P_t^{\text{nondurables+services}}\,\mathrm{Population}_t}
$$

## Basic regressions and estimation

Table 1 fits transformed consumption for $\sigma=0.2$ and $1.0$, and the
consumption-level equation with an intercept:

$$
z_t=c_t^{-1/\sigma},
\qquad z_t=\gamma z_{t-1}+e_t
$$

$$
c_t=a+bc_{t-1}+e_t
$$

For each regression's response vector $v$ and design matrix $X$:

$$
\widehat\theta=(X^\mathsf{T}X)^{-1}X^\mathsf{T}v,
\qquad \widehat v=X\widehat\theta,
\qquad \widehat e=v-\widehat v
$$

Solve the least-squares system numerically, for example with QR or SVD.

$$
\mathrm{SSE}=\widehat e^\mathsf{T}\widehat e,
\qquad \widehat s=\sqrt{\frac{\mathrm{SSE}}{n-k}},
\qquad \mathrm{Cov}(\widehat\theta)=\widehat s^2(X^\mathsf{T}X)^{-1}
$$

$$
R^2=1-\frac{\mathrm{SSE}}{\sum_t(v_t-\bar v)^2},
\qquad \mathrm{DW}=
\frac{\sum_{t=2}^{n}(\widehat e_t-\widehat e_{t-1})^2}
{\sum_{t=1}^{n}\widehat e_t^2}
$$

For the no-intercept transformed regression, a centered $R^2$ and an uncentered
one differ; the latter replaces the denominator with $\sum_tv_t^2$.

## Lag tests

Section IV adds consumption lags two through four:

$$
c_t=a+\sum_{j=1}^{4}b_jc_{t-j}+e_t,
\qquad H_0:b_2=b_3=b_4=0
$$

Section V adds one income lag, four unrestricted income lags, and a twelve-quarter
Almon income lag, each beside the first consumption lag:

$$
c_t=a+bc_{t-1}+\sum_{j=1}^{L}d_jy_{t-j}+e_t,
\qquad L\in\{1,4,12\},
\qquad H_0:d_1=\cdots=d_L=0
$$

For the Almon specification, construct polynomial lag regressors and estimate
their coefficients:

$$
d_j=\sum_{\ell=0}^{p}h_\ell j^\ell,
\qquad Z_{\ell,t}=\sum_{j=1}^{12}j^\ell y_{t-j},
\qquad \sum_{j=1}^{12}d_jy_{t-j}=\sum_{\ell=0}^{p}h_\ell Z_{\ell,t}
$$

The article specifies twelve quarters without stating the polynomial degree;
the degree is part of the estimation specification, not an identified paper value.

## Stock-price test

Section VI adds four stock-index lags:

$$
c_t=a+bc_{t-1}+\sum_{j=1}^{4}d_js_{t-j}+e_t,
\qquad H_0:d_1=d_2=d_3=d_4=0
$$

## Joint exclusion calculation

Fit restricted and unrestricted regressions on the same rows. Let $q$ be the
number of independent restrictions and $k_U$ the unrestricted parameter count.

$$
F=\frac{(\mathrm{SSE}_R-\mathrm{SSE}_U)/q}
{\mathrm{SSE}_U/(n-k_U)},
\qquad p_F=\Pr(F_{q,n-k_U}\geq F)
$$

For Almon lags, test the polynomial coefficients jointly and count their
independent restrictions, rather than twelve freely estimated coefficients.

Reported tests at 5%:

| Added variables | $F$ | Critical $F$ |
| --- | ---: | ---: |
| Consumption lags 2-4 | 1.7 | 2.7 |
| One disposable-income lag | 0.1 | 3.9 |
| Four disposable-income lags | 2.0 | 2.4 |
| Twelve-quarter Almon income lag | 2.0 | 2.7 |
| Four stock-index lags | 6.5 | 2.4 |

## Interpretation and forecast

The stock-price result rejects the pure hypothesis. Hall retains a version with
brief adjustment delays. These predictive regressions are not structural
consumption functions, and the paper does not estimate permanent income.

For the pure approximation:

$$
\widehat c_{t+h\mid t}=\lambda^hc_t
$$

For the quadratic equation:

$$
\widehat c_{t+h\mid t}=\gamma^hc_t+
\beta_0\sum_{j=0}^{h-1}\gamma^j
$$

Policy affects consumption through revisions to permanent income; information
already incorporated in current consumption does not supply another forecast gain.
