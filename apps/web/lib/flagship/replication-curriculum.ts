export type ConceptNode = {
  id: string;
  title: string;
  summary: string;
  prerequisites: readonly string[];
};

export const concepts: readonly ConceptNode[] = [
  { id: 'european-payoffs', title: 'European payoffs', prerequisites: [],
    summary: 'A call gives its holder the right to buy one share for K at expiry. A put gives the right to sell it for K. Exercise the right only when it improves on the market price.' },
  { id: 'discounting', title: 'Discounting', prerequisites: [],
    summary: 'At a constant continuously compounded annual rate r, one unit of cash grows to exp(rτ) in τ years. To receive K at expiry, invest K exp(−rτ) today.' },
  { id: 'static-replication', title: 'Static replication', prerequisites: ['european-payoffs', 'discounting'],
    summary: 'Choose quantities of securities today and hold them to expiry. If the holdings deliver the same cash flows as a claim in every state, the law of one price gives the value of the claim.' },
  { id: 'put-call-parity', title: 'Put–call parity', prerequisites: ['static-replication'],
    summary: 'A share protected by a put and a call backed by a bond deliver the same expiry value. Matching the portfolios ties together four prices observed today.' },
];

export const levels = [
  { id: 'intuition', title: 'Intuition',
    text: 'Imagine wanting one share at expiry with a floor of 100 on its value. You can buy a share and insure it with a 100-strike put. Or you can set aside enough cash to receive 100 and buy a 100-strike call. Whichever route you take, you finish with the greater of 100 and the share price.' },
  { id: 'undergraduate', title: 'Undergraduate',
    text: 'Above the strike the call pays Sₜ − K at expiry and the put expires worthless. Below the strike the put supplies the shortfall K − Sₜ and the call expires worthless. The two portfolios match in both cases and at the strike. This comparison works for any distribution of the expiry price.' },
  { id: 'graduate', title: 'Graduate',
    text: 'Let B be the money-market account and let Q be a pricing measure under which S/B is a martingale. Discount the payoff identity and take its conditional expectation under Q. Linearity prices the difference, while the martingale property values the discounted share at today’s spot. Any such Q gives the same spread even if the market admits several pricing measures.' },
  { id: 'practice', title: 'Desk application',
    text: 'Use a parity residual to investigate a pair of option marks. Establish the contract multiplier, expiry, exercise style, observation time and financing convention first. A dividend, a stale leg or a bid–ask spread can each explain an apparent discrepancy. The lab supplies theoretical marks for this diagnostic.' },
] as const;

type Equation = { text: string; mathml: string };
type DerivationStep = { id: string; title: string; kind: string; body: string; equation: Equation };

// Only static, authored markup enters these equations. The text also serves as a spoken label.
function equation(text: string, children: string): Equation {
  return { text, mathml: `<math xmlns="http://www.w3.org/1998/Math/MathML" display="block" aria-label="${text}"><mrow>${children}</mrow></math>` };
}

const terminalSpot = '<msub><mi>S</mi><mi>T</mi></msub>';
const discountedStrike = '<mi>K</mi><msup><mi>e</mi><mrow><mo>−</mo><mi>r</mi><mi>τ</mi></mrow></msup>';

export const derivation: readonly DerivationStep[] = [
  { id: 'payoffs', kind: 'Definition', title: 'Write the two expiry payoffs',
    body: 'Use x⁺ for the greater of x and zero. The call benefits from a price above the strike. The put benefits from a price below it. Subtract their payoffs and the two pieces join into a straight line, including at the strike.',
    equation: equation('Call payoff minus put payoff equals the expiry share price minus the strike.',
      `<msup><mrow><mo>(</mo>${terminalSpot}<mo>−</mo><mi>K</mi><mo>)</mo></mrow><mo>+</mo></msup><mo>−</mo><msup><mrow><mo>(</mo><mi>K</mi><mo>−</mo>${terminalSpot}<mo>)</mo></mrow><mo>+</mo></msup><mo>=</mo>${terminalSpot}<mo>−</mo><mi>K</mi>`) },
  { id: 'cashflows', kind: 'Replication', title: 'Match the cash flows in every state',
    body: 'Portfolio A holds a call and a bond paying K. Portfolio B holds one put and one share. Above K, both deliver the share value. Below K, both deliver K. At exactly K both options expire worthless and each portfolio still delivers K.',
    equation: equation('Call payoff plus strike equals put payoff plus expiry share price, equal to the larger of the expiry share price and strike.',
      `<msub><mi>C</mi><mi>T</mi></msub><mo>+</mo><mi>K</mi><mo>=</mo><msub><mi>P</mi><mi>T</mi></msub><mo>+</mo>${terminalSpot}<mo>=</mo><mi>max</mi><mo>(</mo>${terminalSpot}<mo>,</mo><mi>K</mi><mo>)</mo>`) },
  { id: 'bond', kind: 'Discounting', title: 'Bring the strike back to today',
    body: 'The bond grows at the continuously compounded funding rate. Solve for the amount that grows to K over the remaining τ years. At expiry the discount factor is one. With a negative rate the present value can exceed the face value.',
    equation: equation('The bond value today equals the strike times the exponential of minus the rate times remaining years.',
      `<mi>B</mi><mo>=</mo>${discountedStrike}`) },
  { id: 'parity', kind: 'No-arbitrage proof', title: 'Price the replicating portfolios',
    body: 'Suppose the two portfolios had different costs today. Buying the cheaper and selling the dearer would release cash immediately. Their future cash flows cancel in every state. The absence of such an arbitrage forces equal costs. Rearranging gives the value of a forward with delivery price K.',
    equation: equation('Call price minus put price equals spot minus the present value of the strike.',
      `<mi>C</mi><mo>−</mo><mi>P</mi><mo>=</mo><mi>S</mi><mo>−</mo>${discountedStrike}`) },
  { id: 'delta', kind: 'Sensitivity', title: 'Differentiate with respect to spot',
    body: 'Hold strike, time, volatility and rate fixed. Where the option values are differentiable, the slope of their difference is one. At a payoff kink each leg lacks an ordinary derivative. The engine assigns half-delta by convention there. The spread itself remains linear.',
    equation: equation('Call delta minus put delta equals one wherever both deltas exist.',
      '<msub><mi>Δ</mi><mi>C</mi></msub><mo>−</mo><msub><mi>Δ</mi><mi>P</mi></msub><mo>=</mo><mn>1</mn>') },
];

export const symbols = [
  { symbol: 'S, S_T', meaning: 'Share price today and at expiry, in currency per share.' },
  { symbol: 'C, P', meaning: 'European call and put premiums today, per underlying share.' },
  { symbol: 'K, B', meaning: 'Contract strike at expiry and its present value today.' },
  { symbol: 'τ, r', meaning: 'Years until expiry and the annual continuously compounded rate.' },
  { symbol: 'σ', meaning: 'Annualized volatility used to price each option in the experiment.' },
  { symbol: 'Δ', meaning: 'Change in premium per unit change in spot, with the other inputs fixed.' },
];

export const assumptions = [
  'Call and put have European exercise, identical strike, expiry, underlying and settlement terms.',
  'The underlying pays no dividends before expiry. Borrowing, lending and short positions are feasible at the modeled prices, without fees or spreads.',
  'The lab uses a flat continuously compounded rate and Black–Scholes prices at constant volatility. Static replication requires matching cash flows and a tradable discount bond. It works under a wider range of price dynamics.',
];

export const application = 'To check a theoretical option book, infer the put from the call, spot and funding curve. Compare that implied mark with the independently valued put. Inspect the price residual in currency per share and the delta difference in shares per option unit. A small residual tests consistency between the legs. A common pricing error can still affect both.';

export const prediction = 'Keep spot, strike, maturity and rate fixed. Double a positive volatility. Predict what changes in the individual premiums and in their difference, then compare the two runs. A change in the spread above numerical tolerance would contradict the replication identity.';

export const references = [
  { title: 'MIT Finance Theory I · Recitation 5, pp. 6–7 · Replicating portfolios', url: 'https://ocw.mit.edu/courses/15-401-finance-theory-i-fall-2008/d0734e7fec7b333f1255a6dc3dff389c_MIT15_401F08_rec05.pdf' },
  { title: 'MIT Topics in Mathematics with Applications in Finance · Lecture 21 · Risk-neutral valuation', url: 'https://ocw.mit.edu/courses/18-642-topics-in-mathematics-with-applications-in-finance-fall-2024/mit18_642_f24_lec21.pdf' },
  { title: 'Options Industry Council · Put/Call Parity · Funding and dividends', url: 'https://www.optionseducation.org/advancedconcepts/put-call-parity' },
];

export type NumericExercise = {
  id: string;
  prompt: string;
  answer: number;
  tolerance: number;
  unit: string;
  hints: readonly string[];
  explanation: string;
  prerequisite: string;
};

export const exercises: readonly NumericExercise[] = [
  { id: 'expiry-floor-v1', prerequisite: 'european-payoffs', unit: 'currency per share', answer: 100, tolerance: 0.005,
    prompt: 'A share closes at 83. You hold one share and a European put with strike 100. What is their combined expiry value, before subtracting the purchase cost?',
    hints: ['Calculate the payment on the put first.', 'Add that payment to the value of the share.'],
    explanation: 'The put delivers 17 and the share is worth 83. Together they deliver 100. Profit would also require the initial cost and a financing convention.' },
  { id: 'implied-put-v1', prerequisite: 'static-replication', unit: 'currency per share', answer: 6, tolerance: 0.005,
    prompt: 'A share costs 102, the matching call costs 9 and a bond paying the strike costs 99. What put premium makes the protected share cost the same as the call and bond?',
    hints: ['Find the cost of the call and bond together.', 'Subtract the share price to obtain the missing premium.'],
    explanation: 'The call and bond cost 108. A put costing 6 brings the protected share to the same 108.' },
  { id: 'discounted-strike-v1', prerequisite: 'discounting', unit: 'currency per share', answer: 4.8770575499286, tolerance: 0.0051,
    prompt: 'Spot and strike are both 100. The annual continuously compounded rate is 5% and expiry is one year away. Find the fair call premium minus the put premium, to two decimals.',
    hints: ['One unit payable in a year costs exp(−0.05) today.', 'Subtract the discounted strike from spot.'],
    explanation: 'Funding 100 at expiry costs about 95.12294 today. The option spread must therefore cost about 4.87706 per share.' },
];

export const implementationExercise = 'Write a function that takes an expiry spot and a strike and returns each portfolio’s terminal value. Use only the four leg payoffs. Test a spot below the strike, a spot equal to it and a spot above it. Compare your results with the lab’s expiry table, then justify equality for every nonnegative spot.';
