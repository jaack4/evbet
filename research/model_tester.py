"""
EV Model Testing Framework

A comprehensive testing environment to evaluate different EV calculation models
against historical bet outcomes from the database.

Usage:
    python model_tester.py [--min-ev MIN_EV] [--sport SPORT] [--plot]

Example:
    python model_tester.py --min-ev 0 --sport NFL --plot
"""

import os
import json
import numpy as np
import pandas as pd
import psycopg2
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()
from psycopg2.extras import RealDictCursor
from abc import ABC, abstractmethod
from scipy import stats
from scipy.special import expit  # sigmoid function
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple
import warnings
warnings.filterwarnings('ignore')

# Optional imports for visualization and calibration
try:
    import matplotlib.pyplot as plt
    HAS_MATPLOTLIB = True
except ImportError:
    HAS_MATPLOTLIB = False
    print("Note: matplotlib not installed. Plotting disabled.")

try:
    from sklearn.calibration import calibration_curve
    from sklearn.isotonic import IsotonicRegression
    HAS_SKLEARN = True
except ImportError:
    HAS_SKLEARN = False
    print("Note: scikit-learn not installed. Calibration model disabled.")


# =============================================================================
# Data Loading
# =============================================================================

class BetDataLoader:
    """Handles loading historical bet data from the database."""
    
    def __init__(self):
        """Initialize database connection."""
        self.conn = psycopg2.connect(
            os.getenv('DATABASE_URL'),
            cursor_factory=RealDictCursor
        )
    
    def load_graded_bets(
        self,
        min_ev: Optional[float] = None,
        max_ev: Optional[float] = None,
        sport: Optional[str] = None,
        bookmaker: Optional[str] = None,
        market: Optional[str] = None,
        min_sample_size: Optional[int] = None,
        limit: Optional[int] = None
    ) -> pd.DataFrame:
        """
        Load graded bets (where win IS NOT NULL) from the database.
        
        Args:
            min_ev: Minimum EV percentage filter
            max_ev: Maximum EV percentage filter
            sport: Filter by sport ('NFL', 'NBA')
            bookmaker: Filter by bookmaker
            market: Filter by market type
            min_sample_size: Minimum sample size filter
            limit: Maximum number of bets to return
            
        Returns:
            DataFrame with all graded bets and their actual outcomes
        """
        filters = ["eb.win IS NOT NULL"]
        params = []
        
        if min_ev is not None:
            filters.append("eb.ev_percent >= %s")
            params.append(min_ev)
        
        if max_ev is not None:
            filters.append("eb.ev_percent <= %s")
            params.append(max_ev)
        
        if sport is not None:
            filters.append("g.sport_title = %s")
            params.append(sport)
        
        if bookmaker is not None:
            filters.append("eb.bookmaker = %s")
            params.append(bookmaker)
        
        if market is not None:
            filters.append("eb.market = %s")
            params.append(market)
        
        if min_sample_size is not None:
            filters.append("eb.sample_size >= %s")
            params.append(min_sample_size)
        
        filter_clause = " AND ".join(filters)
        limit_clause = f"LIMIT {limit}" if limit else ""
        
        query = f"""
            SELECT 
                eb.id,
                eb.game_id,
                eb.bookmaker,
                eb.market,
                eb.player,
                eb.outcome,
                eb.betting_line,
                eb.sharp_mean,
                eb.std_dev,
                eb.implied_means,
                eb.sample_size,
                eb.mean_diff,
                eb.ev_percent,
                eb.price,
                eb.true_prob,
                eb.home_team,
                eb.away_team,
                eb.commence_time,
                eb.created_at,
                eb.win,
                eb.actual_value,
                g.sport_title
            FROM ev_bets eb
            JOIN games g ON eb.game_id = g.id
            WHERE {filter_clause}
            ORDER BY eb.commence_time DESC
            {limit_clause}
        """
        
        with self.conn.cursor() as cur:
            cur.execute(query, tuple(params))
            rows = cur.fetchall()
        
        if not rows:
            return pd.DataFrame()
        
        df = pd.DataFrame(rows)
        
        # Convert decimal columns to float (PostgreSQL returns decimal.Decimal)
        decimal_columns = [
            'betting_line', 'sharp_mean', 'std_dev', 'mean_diff', 
            'ev_percent', 'price', 'true_prob', 'actual_value'
        ]
        for col in decimal_columns:
            if col in df.columns:
                df[col] = pd.to_numeric(df[col], errors='coerce')
        
        # Parse implied_means JSON
        df['implied_means'] = df['implied_means'].apply(
            lambda x: x if isinstance(x, list) else (json.loads(x) if x else [])
        )
        
        # Convert win to int for calculations (1 = win, 0 = loss)
        df['win_int'] = df['win'].astype(int)
        
        return df
    
    def get_bet_counts_by_sport(self) -> Dict[str, int]:
        """Get count of graded bets by sport."""
        with self.conn.cursor() as cur:
            cur.execute("""
                SELECT g.sport_title, COUNT(*) as count
                FROM ev_bets eb
                JOIN games g ON eb.game_id = g.id
                WHERE eb.win IS NOT NULL
                GROUP BY g.sport_title
            """)
            return {row['sport_title']: row['count'] for row in cur.fetchall()}
    
    def get_unique_markets(self) -> List[str]:
        """Get list of unique markets in graded bets."""
        with self.conn.cursor() as cur:
            cur.execute("""
                SELECT DISTINCT market FROM ev_bets WHERE win IS NOT NULL
            """)
            return [row['market'] for row in cur.fetchall()]
    
    def get_unique_bookmakers(self) -> List[str]:
        """Get list of unique bookmakers in graded bets."""
        with self.conn.cursor() as cur:
            cur.execute("""
                SELECT DISTINCT bookmaker FROM ev_bets WHERE win IS NOT NULL
            """)
            return [row['bookmaker'] for row in cur.fetchall()]
    
    def close(self):
        """Close database connection."""
        if self.conn:
            self.conn.close()
    
    def __enter__(self):
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()


# =============================================================================
# Base Model Class
# =============================================================================

@dataclass
class ModelPrediction:
    """Stores prediction results for a single bet."""
    true_prob: float
    ev_percent: float
    kelly_fraction: Optional[float] = None
    confidence: Optional[float] = None


class EVModel(ABC):
    """Abstract base class for all EV calculation models."""
    
    name: str = "Base Model"
    description: str = "Base class for EV models"
    
    @abstractmethod
    def calculate_true_prob(self, bet: pd.Series) -> float:
        """
        Calculate the true probability of the bet winning.
        
        Args:
            bet: Series containing bet data (betting_line, sharp_mean, std_dev, etc.)
            
        Returns:
            True probability (0 to 1)
        """
        pass
    
    def calculate_ev(self, bet: pd.Series, true_prob: Optional[float] = None) -> float:
        """
        Calculate EV percentage for a bet.
        
        Args:
            bet: Series containing bet data
            true_prob: Pre-calculated true probability (optional)
            
        Returns:
            EV percentage
        """
        if true_prob is None:
            true_prob = self.calculate_true_prob(bet)
        
        price = float(bet['price'])
        ev_percent = ((true_prob * price) - 1) * 100
        return ev_percent
    
    def calculate_kelly_fraction(self, bet: pd.Series, true_prob: Optional[float] = None) -> float:
        """
        Calculate Kelly criterion fraction for optimal bet sizing.
        
        Formula: f* = (p*b - q) / b
        where p = win prob, q = lose prob, b = decimal odds - 1
        
        Args:
            bet: Series containing bet data
            true_prob: Pre-calculated true probability (optional)
            
        Returns:
            Kelly fraction (can be negative if -EV)
        """
        if true_prob is None:
            true_prob = self.calculate_true_prob(bet)
        
        price = float(bet['price'])
        b = price - 1  # Net odds (profit per unit wagered)
        q = 1 - true_prob
        
        if b <= 0:
            return 0.0
        
        kelly = (true_prob * b - q) / b
        return kelly
    
    def predict(self, bet: pd.Series) -> ModelPrediction:
        """
        Generate full prediction for a bet.
        
        Args:
            bet: Series containing bet data
            
        Returns:
            ModelPrediction with all calculated values
        """
        true_prob = self.calculate_true_prob(bet)
        ev_percent = self.calculate_ev(bet, true_prob)
        kelly = self.calculate_kelly_fraction(bet, true_prob)
        
        return ModelPrediction(
            true_prob=true_prob,
            ev_percent=ev_percent,
            kelly_fraction=kelly
        )
    
    def predict_batch(self, bets: pd.DataFrame) -> pd.DataFrame:
        """
        Generate predictions for a batch of bets.
        
        Args:
            bets: DataFrame containing bet data
            
        Returns:
            DataFrame with predictions added
        """
        results = bets.copy()
        
        predictions = [self.predict(bet) for _, bet in bets.iterrows()]
        
        results[f'{self.name}_true_prob'] = [p.true_prob for p in predictions]
        results[f'{self.name}_ev_percent'] = [p.ev_percent for p in predictions]
        results[f'{self.name}_kelly'] = [p.kelly_fraction for p in predictions]
        
        return results


# =============================================================================
# Model Implementations
# =============================================================================

class BaselineModel(EVModel):
    """
    Baseline model matching the current Game.py implementation.
    Uses Normal distribution with sharp book mean aggregation.
    """
    
    name = "Baseline"
    description = "Normal distribution with sharp book mean (current implementation)"
    
    def calculate_true_prob(self, bet: pd.Series) -> float:
        line = float(bet['betting_line'])
        sharp_mean = float(bet['sharp_mean'])
        std_dev = bet['std_dev']
        outcome = bet['outcome']
        
        # Check for valid std_dev
        if pd.isna(std_dev) or std_dev <= 0:
            # Fallback to mean comparison
            if outcome == 'Over':
                return 1.0 if sharp_mean > line else 0.0
            else:
                return 1.0 if sharp_mean < line else 0.0
        
        std_dev = float(std_dev)
        
        # Use Normal distribution
        if outcome == 'Over':
            return 1 - stats.norm.cdf(line, loc=sharp_mean, scale=std_dev)
        else:
            return stats.norm.cdf(line, loc=sharp_mean, scale=std_dev)


class WeightedSharpModel(EVModel):
    """
    Weights sharp book implied means by historical accuracy.
    Books that have been more accurate get higher weight.
    """
    
    name = "WeightedSharp"
    description = "Weights sharp books by historical accuracy"
    
    def __init__(self, book_weights: Optional[Dict[str, float]] = None):
        """
        Initialize with optional custom book weights.
        
        Args:
            book_weights: Dict mapping bookmaker to weight (default uses equal weights)
        """
        # Default weights based on typical sharp book reputation
        self.book_weights = book_weights or {
            'fanduel': 1.0,
            'draftkings': 1.0,
            'pinnacle': 1.2,  # Pinnacle is typically sharper
            'betmgm': 0.9,
            'caesars': 0.9,
        }
        self.default_weight = 1.0
    
    def _get_weighted_mean(self, bet: pd.Series) -> float:
        """Calculate weighted mean from implied_means."""
        implied_means = bet.get('implied_means', [])
        
        if not implied_means or len(implied_means) == 0:
            return float(bet['sharp_mean'])
        
        total_weight = 0
        weighted_sum = 0
        
        for item in implied_means:
            if isinstance(item, dict):
                bookmaker = item.get('bookmaker', '').lower()
                implied_mean = item.get('implied_mean')
                
                if implied_mean is not None:
                    weight = self.book_weights.get(bookmaker, self.default_weight)
                    weighted_sum += weight * implied_mean
                    total_weight += weight
        
        if total_weight == 0:
            return float(bet['sharp_mean'])
        
        return weighted_sum / total_weight
    
    def calculate_true_prob(self, bet: pd.Series) -> float:
        line = float(bet['betting_line'])
        sharp_mean = self._get_weighted_mean(bet)
        std_dev = bet['std_dev']
        outcome = bet['outcome']
        
        if pd.isna(std_dev) or std_dev <= 0:
            if outcome == 'Over':
                return 1.0 if sharp_mean > line else 0.0
            else:
                return 1.0 if sharp_mean < line else 0.0
        
        std_dev = float(std_dev)
        
        if outcome == 'Over':
            return 1 - stats.norm.cdf(line, loc=sharp_mean, scale=std_dev)
        else:
            return stats.norm.cdf(line, loc=sharp_mean, scale=std_dev)


class ConfidenceAdjustedModel(EVModel):
    """
    Adjusts true probability based on sample size confidence.
    Low sample sizes result in probabilities pushed toward 0.5.
    """
    
    name = "ConfidenceAdj"
    description = "Adjusts probability based on sample size confidence"
    
    def __init__(self, min_confidence: float = 0.5, confidence_scale: float = 10):
        """
        Initialize confidence parameters.
        
        Args:
            min_confidence: Minimum confidence factor (0 to 1)
            confidence_scale: Sample size at which confidence is ~90%
        """
        self.min_confidence = min_confidence
        self.confidence_scale = confidence_scale
    
    def _get_confidence_factor(self, sample_size: int) -> float:
        """Calculate confidence factor based on sample size."""
        if sample_size <= 1:
            return self.min_confidence
        
        # Confidence increases with sqrt of sample size, asymptotically approaching 1
        confidence = 1 - (1 / np.sqrt(sample_size / self.confidence_scale + 1))
        return max(self.min_confidence, min(1.0, confidence))
    
    def calculate_true_prob(self, bet: pd.Series) -> float:
        line = float(bet['betting_line'])
        sharp_mean = float(bet['sharp_mean'])
        std_dev = bet['std_dev']
        outcome = bet['outcome']
        sample_size_raw = bet.get('sample_size', 1)
        sample_size = int(sample_size_raw) if pd.notna(sample_size_raw) and sample_size_raw else 1
        
        # Calculate base probability
        if pd.isna(std_dev) or std_dev <= 0:
            if outcome == 'Over':
                base_prob = 1.0 if sharp_mean > line else 0.0
            else:
                base_prob = 1.0 if sharp_mean < line else 0.0
        else:
            std_dev = float(std_dev)
            if outcome == 'Over':
                base_prob = 1 - stats.norm.cdf(line, loc=sharp_mean, scale=std_dev)
            else:
                base_prob = stats.norm.cdf(line, loc=sharp_mean, scale=std_dev)
        
        # Apply confidence adjustment - push toward 0.5 for low confidence
        confidence = self._get_confidence_factor(sample_size)
        adjusted_prob = 0.5 + (base_prob - 0.5) * confidence
        
        return adjusted_prob


class MarketConsensusModel(EVModel):
    """
    Uses all available bookmaker lines with inverse-variance weighting.
    Assumes market consensus is efficient.
    """
    
    name = "MarketConsensus"
    description = "Inverse-variance weighted market consensus"
    
    def _get_consensus_mean(self, bet: pd.Series) -> Tuple[float, float]:
        """Calculate consensus mean using inverse-variance weighting."""
        implied_means = bet.get('implied_means', [])
        
        if not implied_means or len(implied_means) == 0:
            return float(bet['sharp_mean']), float(bet.get('std_dev', 1) or 1)
        
        means = []
        for item in implied_means:
            if isinstance(item, dict):
                implied_mean = item.get('implied_mean')
                if implied_mean is not None:
                    means.append(implied_mean)
        
        if len(means) == 0:
            return float(bet['sharp_mean']), float(bet.get('std_dev', 1) or 1)
        
        # Simple average as consensus (could be improved with variance weighting)
        consensus_mean = np.mean(means)
        
        # Reduce std_dev when more books agree (more confidence)
        base_std = float(bet.get('std_dev', 1) or 1)
        adjusted_std = base_std / np.sqrt(len(means))
        
        return consensus_mean, max(adjusted_std, 0.1)
    
    def calculate_true_prob(self, bet: pd.Series) -> float:
        line = float(bet['betting_line'])
        outcome = bet['outcome']
        
        consensus_mean, consensus_std = self._get_consensus_mean(bet)
        
        if consensus_std <= 0:
            if outcome == 'Over':
                return 1.0 if consensus_mean > line else 0.0
            else:
                return 1.0 if consensus_mean < line else 0.0
        
        if outcome == 'Over':
            return 1 - stats.norm.cdf(line, loc=consensus_mean, scale=consensus_std)
        else:
            return stats.norm.cdf(line, loc=consensus_mean, scale=consensus_std)


class PoissonModel(EVModel):
    """
    Uses Poisson distribution for ALL statistics.
    Treats sharp_mean as lambda parameter.
    """
    
    name = "Poisson"
    description = "Poisson distribution for all markets"
    
    def calculate_true_prob(self, bet: pd.Series) -> float:
        line = float(bet['betting_line'])
        sharp_mean = float(bet['sharp_mean'])
        outcome = bet['outcome']
        
        # Poisson requires positive mean
        if sharp_mean <= 0:
            if outcome == 'Over':
                return 0.0
            else:
                return 1.0
        
        # Poisson: P(X > line) = 1 - P(X <= floor(line))
        if outcome == 'Over':
            return 1 - stats.poisson.cdf(int(np.floor(line)), mu=sharp_mean)
        else:
            # Under: P(X < line) = P(X <= floor(line) - 1) for integer lines
            # For non-integer lines: P(X <= floor(line))
            if line == int(line):
                return stats.poisson.cdf(int(line) - 1, mu=sharp_mean)
            else:
                return stats.poisson.cdf(int(np.floor(line)), mu=sharp_mean)


class LogNormalModel(EVModel):
    """
    Uses Log-Normal distribution for ALL statistics.
    Assumes right-skewed distribution for all markets.
    """
    
    name = "LogNormal"
    description = "Log-Normal distribution for all markets"
    
    def calculate_true_prob(self, bet: pd.Series) -> float:
        line = float(bet['betting_line'])
        sharp_mean = float(bet['sharp_mean'])
        std_dev = bet['std_dev']
        outcome = bet['outcome']
        
        # Log-Normal requires positive mean and std_dev
        if sharp_mean <= 0:
            if outcome == 'Over':
                return 0.0
            else:
                return 1.0
        
        if line <= 0:
            return 1.0 if outcome == 'Over' else 0.0
        
        # Handle missing std_dev - estimate from coefficient of variation
        if pd.isna(std_dev) or std_dev <= 0:
            # Use typical CV of ~0.3 for sports stats
            std_dev = sharp_mean * 0.3
        else:
            std_dev = float(std_dev)
        
        # Convert to log-normal parameters
        # mu_ln = ln(mean^2 / sqrt(var + mean^2))
        # sigma_ln = sqrt(ln(1 + var/mean^2))
        variance = std_dev ** 2
        mu_ln = np.log(sharp_mean ** 2 / np.sqrt(variance + sharp_mean ** 2))
        sigma_ln = np.sqrt(np.log(1 + variance / sharp_mean ** 2))
        
        if outcome == 'Over':
            return 1 - stats.lognorm.cdf(line, s=sigma_ln, scale=np.exp(mu_ln))
        else:
            return stats.lognorm.cdf(line, s=sigma_ln, scale=np.exp(mu_ln))


class KellyModel(EVModel):
    """
    Uses Kelly criterion as a confidence measure.
    Only predicts positive when Kelly fraction exceeds threshold.
    """
    
    name = "Kelly"
    description = "Kelly criterion-based probability adjustment"
    
    def __init__(self, kelly_threshold: float = 0.02):
        """
        Initialize with Kelly threshold.
        
        Args:
            kelly_threshold: Minimum Kelly fraction to consider +EV
        """
        self.kelly_threshold = kelly_threshold
    
    def calculate_true_prob(self, bet: pd.Series) -> float:
        line = float(bet['betting_line'])
        sharp_mean = float(bet['sharp_mean'])
        std_dev = bet['std_dev']
        outcome = bet['outcome']
        price = float(bet['price'])
        
        # Calculate base probability
        if pd.isna(std_dev) or std_dev <= 0:
            if outcome == 'Over':
                base_prob = 1.0 if sharp_mean > line else 0.0
            else:
                base_prob = 1.0 if sharp_mean < line else 0.0
        else:
            std_dev = float(std_dev)
            if outcome == 'Over':
                base_prob = 1 - stats.norm.cdf(line, loc=sharp_mean, scale=std_dev)
            else:
                base_prob = stats.norm.cdf(line, loc=sharp_mean, scale=std_dev)
        
        # Calculate Kelly fraction
        b = price - 1
        if b > 0:
            kelly = (base_prob * b - (1 - base_prob)) / b
        else:
            kelly = 0
        
        # Adjust probability based on Kelly
        # If Kelly is below threshold, push probability toward break-even
        if kelly < self.kelly_threshold:
            break_even_prob = 1 / price
            adjustment = (self.kelly_threshold - kelly) / self.kelly_threshold
            adjusted_prob = base_prob - adjustment * (base_prob - break_even_prob)
            return max(0, min(1, adjusted_prob))
        
        return base_prob


class EdgeDecayModel(EVModel):
    """
    Accounts for edge decay as game approaches.
    Earlier lines may have larger edges that shrink over time.
    """
    
    name = "EdgeDecay"
    description = "Accounts for edge decay over time"
    
    def __init__(self, decay_hours: float = 24):
        """
        Initialize decay parameters.
        
        Args:
            decay_hours: Hours before game when edge is at 50%
        """
        self.decay_hours = decay_hours
    
    def _get_decay_factor(self, bet: pd.Series) -> float:
        """Calculate decay factor based on time to game."""
        created_at = bet.get('created_at')
        commence_time = bet.get('commence_time')
        
        if created_at is None or commence_time is None:
            return 1.0
        
        try:
            # Calculate hours until game
            time_diff = commence_time - created_at
            hours_to_game = time_diff.total_seconds() / 3600
            
            if hours_to_game <= 0:
                return 0.5  # Edge mostly gone for in-game
            
            # Exponential decay: factor = 1 - 0.5 * exp(-hours/decay_hours)
            decay = 1 - 0.5 * np.exp(-hours_to_game / self.decay_hours)
            return max(0.5, min(1.0, decay))
        except:
            return 1.0
    
    def calculate_true_prob(self, bet: pd.Series) -> float:
        line = float(bet['betting_line'])
        sharp_mean = float(bet['sharp_mean'])
        std_dev = bet['std_dev']
        outcome = bet['outcome']
        
        # Calculate base probability
        if pd.isna(std_dev) or std_dev <= 0:
            if outcome == 'Over':
                base_prob = 1.0 if sharp_mean > line else 0.0
            else:
                base_prob = 1.0 if sharp_mean < line else 0.0
        else:
            std_dev = float(std_dev)
            if outcome == 'Over':
                base_prob = 1 - stats.norm.cdf(line, loc=sharp_mean, scale=std_dev)
            else:
                base_prob = stats.norm.cdf(line, loc=sharp_mean, scale=std_dev)
        
        # Apply decay - push probability toward 0.5 for stale lines
        decay_factor = self._get_decay_factor(bet)
        adjusted_prob = 0.5 + (base_prob - 0.5) * decay_factor
        
        return adjusted_prob


class CalibratedModel(EVModel):
    """
    Uses isotonic regression to calibrate probabilities.
    Requires training on historical data first.
    """
    
    name = "Calibrated"
    description = "Isotonic regression calibrated probabilities"
    
    def __init__(self):
        self.calibrator = None
        self.is_fitted = False
        self.baseline = BaselineModel()
    
    def fit(self, bets: pd.DataFrame):
        """
        Fit the calibrator on historical data.
        
        Args:
            bets: DataFrame with 'true_prob' and 'win_int' columns
        """
        if not HAS_SKLEARN:
            print("Warning: scikit-learn not available. Using uncalibrated probabilities.")
            return
        
        # Get baseline predictions
        baseline_probs = []
        for _, bet in bets.iterrows():
            prob = self.baseline.calculate_true_prob(bet)
            baseline_probs.append(prob)
        
        X = np.array(baseline_probs)
        y = bets['win_int'].values
        
        # Fit isotonic regression
        self.calibrator = IsotonicRegression(out_of_bounds='clip')
        self.calibrator.fit(X, y)
        self.is_fitted = True
    
    def calculate_true_prob(self, bet: pd.Series) -> float:
        # Get baseline probability
        base_prob = self.baseline.calculate_true_prob(bet)
        
        # Apply calibration if fitted
        if self.is_fitted and self.calibrator is not None:
            try:
                calibrated = self.calibrator.predict([base_prob])[0]
                return float(calibrated)
            except:
                return base_prob
        
        return base_prob


class EnsembleModel(EVModel):
    """
    Combines predictions from multiple models.
    Weights can be equal or based on historical performance.
    """
    
    name = "Ensemble"
    description = "Weighted combination of multiple models"
    
    def __init__(self, models: Optional[List[EVModel]] = None, weights: Optional[List[float]] = None):
        """
        Initialize ensemble with models and weights.
        
        Args:
            models: List of EVModel instances (default uses all basic models)
            weights: List of weights for each model (default is equal weights)
        """
        self.models = models or [
            BaselineModel(),
            ConfidenceAdjustedModel(),
            PoissonModel(),
            LogNormalModel(),
        ]
        
        if weights is None:
            self.weights = [1.0] * len(self.models)
        else:
            self.weights = weights
        
        # Normalize weights
        total = sum(self.weights)
        self.weights = [w / total for w in self.weights]
    
    def calculate_true_prob(self, bet: pd.Series) -> float:
        weighted_sum = 0
        
        for model, weight in zip(self.models, self.weights):
            prob = model.calculate_true_prob(bet)
            weighted_sum += weight * prob
        
        return weighted_sum
    
    def set_weights(self, weights: List[float]):
        """Update model weights."""
        if len(weights) != len(self.models):
            raise ValueError("Number of weights must match number of models")
        
        total = sum(weights)
        self.weights = [w / total for w in weights]


# =============================================================================
# Metrics Calculator
# =============================================================================

class MetricsCalculator:
    """Calculates various performance metrics for model evaluation."""
    
    @staticmethod
    def calculate_roi(predictions: pd.DataFrame, prob_col: str, price_col: str = 'price', 
                      win_col: str = 'win_int', ev_threshold: float = 0) -> float:
        """
        Calculate ROI assuming flat betting on all +EV bets.
        
        Args:
            predictions: DataFrame with predictions and outcomes
            prob_col: Column name for predicted probability
            price_col: Column name for decimal odds
            win_col: Column name for actual outcome (1/0)
            ev_threshold: Minimum EV to include bet
            
        Returns:
            ROI as percentage
        """
        # Calculate EV for filtering
        ev_col = f'{prob_col}_ev'
        predictions = predictions.copy()
        predictions[ev_col] = ((predictions[prob_col] * predictions[price_col]) - 1) * 100
        
        # Filter by EV threshold
        bets = predictions[predictions[ev_col] >= ev_threshold]
        
        if len(bets) == 0:
            return 0.0
        
        # Calculate returns
        total_wagered = len(bets)
        total_returns = (bets[win_col] * bets[price_col]).sum()
        
        roi = ((total_returns - total_wagered) / total_wagered) * 100
        return roi
    
    @staticmethod
    def calculate_win_rate(predictions: pd.DataFrame, win_col: str = 'win_int') -> float:
        """Calculate actual win rate."""
        if len(predictions) == 0:
            return 0.0
        return predictions[win_col].mean() * 100
    
    @staticmethod
    def calculate_brier_score(predictions: pd.DataFrame, prob_col: str, 
                              win_col: str = 'win_int') -> float:
        """
        Calculate Brier score (lower is better).
        
        Brier = mean((predicted_prob - actual_outcome)^2)
        """
        if len(predictions) == 0:
            return 1.0
        
        predicted = predictions[prob_col].values
        actual = predictions[win_col].values
        
        brier = np.mean((predicted - actual) ** 2)
        return brier
    
    @staticmethod
    def calculate_log_loss(predictions: pd.DataFrame, prob_col: str,
                           win_col: str = 'win_int', eps: float = 1e-15) -> float:
        """
        Calculate log loss (lower is better).
        
        Log loss = -mean(y*log(p) + (1-y)*log(1-p))
        """
        if len(predictions) == 0:
            return float('inf')
        
        predicted = np.clip(predictions[prob_col].values, eps, 1 - eps)
        actual = predictions[win_col].values
        
        log_loss = -np.mean(actual * np.log(predicted) + (1 - actual) * np.log(1 - predicted))
        return log_loss
    
    @staticmethod
    def calculate_calibration_error(predictions: pd.DataFrame, prob_col: str,
                                    win_col: str = 'win_int', n_bins: int = 10) -> float:
        """
        Calculate Expected Calibration Error (ECE).
        
        ECE = sum(|bin_accuracy - bin_confidence| * bin_size / total)
        """
        if len(predictions) == 0:
            return 1.0
        
        predicted = predictions[prob_col].values
        actual = predictions[win_col].values
        
        # Create bins
        bin_edges = np.linspace(0, 1, n_bins + 1)
        ece = 0.0
        
        for i in range(n_bins):
            mask = (predicted >= bin_edges[i]) & (predicted < bin_edges[i + 1])
            if mask.sum() > 0:
                bin_accuracy = actual[mask].mean()
                bin_confidence = predicted[mask].mean()
                bin_size = mask.sum()
                ece += abs(bin_accuracy - bin_confidence) * bin_size
        
        ece /= len(predictions)
        return ece
    
    @staticmethod
    def calculate_sharpe_ratio(predictions: pd.DataFrame, prob_col: str,
                               price_col: str = 'price', win_col: str = 'win_int',
                               ev_threshold: float = 0) -> float:
        """
        Calculate Sharpe ratio of returns.
        
        Sharpe = mean(returns) / std(returns)
        """
        # Calculate EV for filtering
        ev_col = f'{prob_col}_ev'
        predictions = predictions.copy()
        predictions[ev_col] = ((predictions[prob_col] * predictions[price_col]) - 1) * 100
        
        # Filter by EV threshold
        bets = predictions[predictions[ev_col] >= ev_threshold]
        
        if len(bets) < 2:
            return 0.0
        
        # Calculate per-bet returns (profit/loss)
        returns = bets[win_col] * bets[price_col] - 1
        
        if returns.std() == 0:
            return 0.0
        
        sharpe = returns.mean() / returns.std()
        return sharpe
    
    @staticmethod
    def calculate_max_drawdown(predictions: pd.DataFrame, prob_col: str,
                               price_col: str = 'price', win_col: str = 'win_int',
                               ev_threshold: float = 0) -> float:
        """
        Calculate maximum drawdown.
        
        Max drawdown = largest peak-to-trough decline in cumulative returns
        """
        # Calculate EV for filtering
        ev_col = f'{prob_col}_ev'
        predictions = predictions.copy()
        predictions[ev_col] = ((predictions[prob_col] * predictions[price_col]) - 1) * 100
        
        # Filter and sort by time
        bets = predictions[predictions[ev_col] >= ev_threshold].copy()
        
        if len(bets) < 2:
            return 0.0
        
        # Sort by commence_time if available
        if 'commence_time' in bets.columns:
            bets = bets.sort_values('commence_time')
        
        # Calculate cumulative returns
        returns = bets[win_col] * bets[price_col] - 1
        cumulative = returns.cumsum()
        
        # Calculate drawdown
        running_max = cumulative.cummax()
        drawdown = running_max - cumulative
        max_drawdown = drawdown.max()
        
        return max_drawdown
    
    @staticmethod
    def calculate_profit_factor(predictions: pd.DataFrame, prob_col: str,
                                price_col: str = 'price', win_col: str = 'win_int',
                                ev_threshold: float = 0) -> float:
        """
        Calculate profit factor.
        
        Profit factor = gross profit / gross loss
        """
        # Calculate EV for filtering
        ev_col = f'{prob_col}_ev'
        predictions = predictions.copy()
        predictions[ev_col] = ((predictions[prob_col] * predictions[price_col]) - 1) * 100
        
        # Filter by EV threshold
        bets = predictions[predictions[ev_col] >= ev_threshold]
        
        if len(bets) == 0:
            return 0.0
        
        # Calculate profits and losses
        returns = bets[win_col] * bets[price_col] - 1
        gross_profit = returns[returns > 0].sum()
        gross_loss = abs(returns[returns < 0].sum())
        
        if gross_loss == 0:
            return float('inf') if gross_profit > 0 else 0.0
        
        return gross_profit / gross_loss


# =============================================================================
# Model Tester
# =============================================================================

class ModelTester:
    """Main testing framework for comparing EV models."""
    
    def __init__(self, data_loader: Optional[BetDataLoader] = None):
        """
        Initialize the model tester.
        
        Args:
            data_loader: BetDataLoader instance (creates new one if not provided)
        """
        self.data_loader = data_loader or BetDataLoader()
        self.metrics = MetricsCalculator()
        self.bets: Optional[pd.DataFrame] = None
        self.results: Dict[str, pd.DataFrame] = {}
    
    def load_data(self, **kwargs) -> pd.DataFrame:
        """
        Load historical bet data.
        
        Args:
            **kwargs: Arguments passed to BetDataLoader.load_graded_bets()
            
        Returns:
            DataFrame with loaded bets
        """
        self.bets = self.data_loader.load_graded_bets(**kwargs)
        print(f"Loaded {len(self.bets)} graded bets")
        return self.bets
    
    def run_model(self, model: EVModel, bets: Optional[pd.DataFrame] = None) -> pd.DataFrame:
        """
        Run a model on the bet data.
        
        Args:
            model: EVModel instance to run
            bets: DataFrame to run on (uses self.bets if not provided)
            
        Returns:
            DataFrame with model predictions added
        """
        if bets is None:
            bets = self.bets
        
        if bets is None or len(bets) == 0:
            raise ValueError("No bet data available. Call load_data() first.")
        
        print(f"Running {model.name} model on {len(bets)} bets...")
        
        # Generate predictions
        results = model.predict_batch(bets)
        
        self.results[model.name] = results
        return results
    
    def calculate_model_metrics(self, model_name: str, ev_thresholds: List[float] = None) -> Dict:
        """
        Calculate all metrics for a model.
        
        Args:
            model_name: Name of the model to evaluate
            ev_thresholds: List of EV thresholds to evaluate at
            
        Returns:
            Dict with all metrics
        """
        if model_name not in self.results:
            raise ValueError(f"Model '{model_name}' has not been run yet.")
        
        if ev_thresholds is None:
            ev_thresholds = [0, 2, 5, 10]
        
        results = self.results[model_name]
        prob_col = f'{model_name}_true_prob'
        
        metrics = {
            'model': model_name,
            'total_bets': len(results),
            'overall_win_rate': self.metrics.calculate_win_rate(results),
            'brier_score': self.metrics.calculate_brier_score(results, prob_col),
            'log_loss': self.metrics.calculate_log_loss(results, prob_col),
            'calibration_error': self.metrics.calculate_calibration_error(results, prob_col),
        }
        
        # Calculate metrics at different EV thresholds
        for threshold in ev_thresholds:
            ev_col = f'{model_name}_ev_percent'
            filtered = results[results[ev_col] >= threshold]
            
            metrics[f'roi_ev{threshold}'] = self.metrics.calculate_roi(
                results, prob_col, ev_threshold=threshold
            )
            metrics[f'sharpe_ev{threshold}'] = self.metrics.calculate_sharpe_ratio(
                results, prob_col, ev_threshold=threshold
            )
            metrics[f'bets_ev{threshold}'] = len(filtered)
            
            if len(filtered) > 0:
                metrics[f'win_rate_ev{threshold}'] = filtered['win_int'].mean() * 100
            else:
                metrics[f'win_rate_ev{threshold}'] = 0.0
        
        # Risk metrics at EV >= 0
        metrics['max_drawdown'] = self.metrics.calculate_max_drawdown(
            results, prob_col, ev_threshold=0
        )
        metrics['profit_factor'] = self.metrics.calculate_profit_factor(
            results, prob_col, ev_threshold=0
        )
        
        return metrics
    
    def calculate_metrics_by_market(self, model_name: str, min_bets: int = 10, 
                                     ev_threshold: float = 0) -> pd.DataFrame:
        """
        Calculate metrics for each market type.
        
        Args:
            model_name: Name of the model to evaluate
            min_bets: Minimum number of bets required to include a market
            ev_threshold: Minimum EV to include bet in calculations
            
        Returns:
            DataFrame with metrics per market
        """
        if model_name not in self.results:
            raise ValueError(f"Model '{model_name}' has not been run yet.")
        
        results = self.results[model_name]
        prob_col = f'{model_name}_true_prob'
        ev_col = f'{model_name}_ev_percent'
        
        market_metrics = []
        
        for market in sorted(results['market'].unique()):
            market_bets = results[results['market'] == market]
            
            # Filter by EV threshold
            filtered_bets = market_bets[market_bets[ev_col] >= ev_threshold]
            
            if len(filtered_bets) >= min_bets:
                # Calculate metrics for this market
                roi = self.metrics.calculate_roi(
                    market_bets, prob_col, ev_threshold=ev_threshold
                )
                win_rate = filtered_bets['win_int'].mean() * 100 if len(filtered_bets) > 0 else 0
                brier = self.metrics.calculate_brier_score(filtered_bets, prob_col)
                avg_ev = filtered_bets[ev_col].mean()
                
                market_metrics.append({
                    'market': market,
                    'total_bets': len(filtered_bets),
                    'wins': filtered_bets['win_int'].sum(),
                    'losses': len(filtered_bets) - filtered_bets['win_int'].sum(),
                    'win_rate': win_rate,
                    'roi': roi,
                    'avg_ev': avg_ev,
                    'brier_score': brier,
                })
        
        return pd.DataFrame(market_metrics)
    
    def compare_models_by_market(self, model_names: List[str] = None, 
                                  min_bets: int = 10, 
                                  ev_threshold: float = 0) -> pd.DataFrame:
        """
        Compare all models' ROI by market side-by-side.
        
        Args:
            model_names: List of model names to compare (all if None)
            min_bets: Minimum bets per market to include
            ev_threshold: Minimum EV threshold
            
        Returns:
            DataFrame with markets as rows and model ROIs as columns
        """
        if model_names is None:
            model_names = list(self.results.keys())
        
        if not model_names:
            raise ValueError("No models have been run yet.")
        
        # Get all unique markets from first model
        first_results = self.results[model_names[0]]
        all_markets = sorted(first_results['market'].unique())
        
        comparison_data = []
        
        for market in all_markets:
            row = {'market': market}
            include_market = False
            
            for model_name in model_names:
                results = self.results[model_name]
                prob_col = f'{model_name}_true_prob'
                ev_col = f'{model_name}_ev_percent'
                
                market_bets = results[results['market'] == market]
                filtered_bets = market_bets[market_bets[ev_col] >= ev_threshold]
                
                if len(filtered_bets) >= min_bets:
                    include_market = True
                    roi = self.metrics.calculate_roi(
                        market_bets, prob_col, ev_threshold=ev_threshold
                    )
                    win_rate = filtered_bets['win_int'].mean() * 100
                    row[f'{model_name}_roi'] = roi
                    row[f'{model_name}_win_rate'] = win_rate
                    row[f'{model_name}_bets'] = len(filtered_bets)
                else:
                    row[f'{model_name}_roi'] = None
                    row[f'{model_name}_win_rate'] = None
                    row[f'{model_name}_bets'] = len(filtered_bets)
            
            if include_market:
                # Determine best model for this market
                roi_cols = [f'{m}_roi' for m in model_names]
                valid_rois = {col: row[col] for col in roi_cols if row[col] is not None}
                if valid_rois:
                    best_col = max(valid_rois, key=valid_rois.get)
                    row['best_model'] = best_col.replace('_roi', '')
                    row['best_roi'] = valid_rois[best_col]
                else:
                    row['best_model'] = None
                    row['best_roi'] = None
                
                comparison_data.append(row)
        
        return pd.DataFrame(comparison_data)
    
    def compare_models(self, models: List[EVModel], ev_thresholds: List[float] = None) -> pd.DataFrame:
        """
        Run and compare multiple models.
        
        Args:
            models: List of EVModel instances to compare
            ev_thresholds: List of EV thresholds to evaluate at
            
        Returns:
            DataFrame comparing all models
        """
        if self.bets is None or len(self.bets) == 0:
            raise ValueError("No bet data available. Call load_data() first.")
        
        all_metrics = []
        
        for model in models:
            # Check if model needs fitting (e.g., CalibratedModel)
            if isinstance(model, CalibratedModel) and not model.is_fitted:
                print(f"Fitting {model.name} model...")
                # Use 70% for training, evaluate on all
                train_size = int(len(self.bets) * 0.7)
                train_bets = self.bets.iloc[:train_size]
                model.fit(train_bets)
            
            # Run model
            self.run_model(model)
            
            # Calculate metrics
            metrics = self.calculate_model_metrics(model.name, ev_thresholds)
            all_metrics.append(metrics)
        
        comparison_df = pd.DataFrame(all_metrics)
        return comparison_df
    
    def get_calibration_data(self, model_name: str, n_bins: int = 10) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        """
        Get calibration curve data for plotting.
        
        Args:
            model_name: Name of the model
            n_bins: Number of calibration bins
            
        Returns:
            Tuple of (bin_centers, bin_accuracies, bin_counts)
        """
        if model_name not in self.results:
            raise ValueError(f"Model '{model_name}' has not been run yet.")
        
        results = self.results[model_name]
        prob_col = f'{model_name}_true_prob'
        
        predicted = results[prob_col].values
        actual = results['win_int'].values
        
        bin_edges = np.linspace(0, 1, n_bins + 1)
        bin_centers = []
        bin_accuracies = []
        bin_counts = []
        
        for i in range(n_bins):
            mask = (predicted >= bin_edges[i]) & (predicted < bin_edges[i + 1])
            if mask.sum() > 0:
                bin_centers.append((bin_edges[i] + bin_edges[i + 1]) / 2)
                bin_accuracies.append(actual[mask].mean())
                bin_counts.append(mask.sum())
        
        return np.array(bin_centers), np.array(bin_accuracies), np.array(bin_counts)
    
    def plot_calibration(self, model_names: List[str] = None, save_path: str = None):
        """
        Plot calibration curves for models.
        
        Args:
            model_names: List of model names to plot (all if None)
            save_path: Path to save plot (displays if None)
        """
        if not HAS_MATPLOTLIB:
            print("Matplotlib not available. Cannot plot.")
            return
        
        if model_names is None:
            model_names = list(self.results.keys())
        
        fig, ax = plt.subplots(figsize=(10, 8))
        
        # Perfect calibration line
        ax.plot([0, 1], [0, 1], 'k--', label='Perfect Calibration')
        
        colors = plt.cm.tab10(np.linspace(0, 1, len(model_names)))
        
        for model_name, color in zip(model_names, colors):
            try:
                centers, accuracies, counts = self.get_calibration_data(model_name)
                ax.plot(centers, accuracies, 'o-', color=color, label=model_name, markersize=8)
            except Exception as e:
                print(f"Could not plot {model_name}: {e}")
        
        ax.set_xlabel('Predicted Probability', fontsize=12)
        ax.set_ylabel('Actual Win Rate', fontsize=12)
        ax.set_title('Model Calibration Comparison', fontsize=14)
        ax.legend(loc='lower right')
        ax.set_xlim([0, 1])
        ax.set_ylim([0, 1])
        ax.grid(True, alpha=0.3)
        
        if save_path:
            plt.savefig(save_path, dpi=150, bbox_inches='tight')
            print(f"Calibration plot saved to {save_path}")
        else:
            plt.show()
    
    def plot_roi_by_threshold(self, model_names: List[str] = None, 
                               thresholds: List[float] = None, save_path: str = None):
        """
        Plot ROI at different EV thresholds.
        
        Args:
            model_names: List of model names to plot
            thresholds: List of EV thresholds
            save_path: Path to save plot
        """
        if not HAS_MATPLOTLIB:
            print("Matplotlib not available. Cannot plot.")
            return
        
        if model_names is None:
            model_names = list(self.results.keys())
        
        if thresholds is None:
            thresholds = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
        
        fig, ax = plt.subplots(figsize=(12, 6))
        
        colors = plt.cm.tab10(np.linspace(0, 1, len(model_names)))
        
        for model_name, color in zip(model_names, colors):
            if model_name not in self.results:
                continue
            
            results = self.results[model_name]
            prob_col = f'{model_name}_true_prob'
            
            rois = []
            bet_counts = []
            for threshold in thresholds:
                roi = self.metrics.calculate_roi(results, prob_col, ev_threshold=threshold)
                rois.append(roi)
                
                ev_col = f'{model_name}_ev_percent'
                count = len(results[results[ev_col] >= threshold])
                bet_counts.append(count)
            
            ax.plot(thresholds, rois, 'o-', color=color, label=model_name, markersize=6)
        
        ax.axhline(y=0, color='k', linestyle='--', alpha=0.5)
        ax.set_xlabel('Minimum EV Threshold (%)', fontsize=12)
        ax.set_ylabel('ROI (%)', fontsize=12)
        ax.set_title('ROI by EV Threshold', fontsize=14)
        ax.legend(loc='best')
        ax.grid(True, alpha=0.3)
        
        if save_path:
            plt.savefig(save_path, dpi=150, bbox_inches='tight')
            print(f"ROI plot saved to {save_path}")
        else:
            plt.show()
    
    def generate_report(self, comparison_df: pd.DataFrame, include_market_breakdown: bool = False,
                        min_market_bets: int = 10) -> str:
        """
        Generate a text report of model comparison.
        
        Args:
            comparison_df: DataFrame from compare_models()
            include_market_breakdown: Whether to include per-market analysis
            min_market_bets: Minimum bets per market to include in breakdown
            
        Returns:
            Formatted report string
        """
        report = []
        report.append("=" * 80)
        report.append("EV MODEL COMPARISON REPORT")
        report.append("=" * 80)
        report.append("")
        
        # Dataset info
        if self.bets is not None:
            report.append(f"Total graded bets: {len(self.bets)}")
            report.append(f"Overall win rate: {self.bets['win_int'].mean() * 100:.2f}%")
            if 'sport_title' in self.bets.columns:
                sports = self.bets['sport_title'].value_counts()
                report.append(f"Sports: {dict(sports)}")
            report.append("")
        
        report.append("-" * 80)
        report.append("PROBABILITY CALIBRATION METRICS (lower is better)")
        report.append("-" * 80)
        
        calib_cols = ['model', 'brier_score', 'log_loss', 'calibration_error']
        calib_df = comparison_df[calib_cols].copy()
        calib_df = calib_df.sort_values('brier_score')
        report.append(calib_df.to_string(index=False))
        report.append("")
        
        report.append("-" * 80)
        report.append("ROI BY EV THRESHOLD")
        report.append("-" * 80)
        
        roi_cols = ['model'] + [c for c in comparison_df.columns if c.startswith('roi_ev')]
        roi_df = comparison_df[roi_cols].copy()
        roi_df = roi_df.sort_values('roi_ev0', ascending=False)
        report.append(roi_df.to_string(index=False))
        report.append("")
        
        report.append("-" * 80)
        report.append("BET COUNTS BY EV THRESHOLD")
        report.append("-" * 80)
        
        count_cols = ['model'] + [c for c in comparison_df.columns if c.startswith('bets_ev')]
        count_df = comparison_df[count_cols].copy()
        report.append(count_df.to_string(index=False))
        report.append("")
        
        report.append("-" * 80)
        report.append("RISK METRICS")
        report.append("-" * 80)
        
        risk_cols = ['model', 'max_drawdown', 'profit_factor', 'sharpe_ev0']
        risk_df = comparison_df[risk_cols].copy()
        risk_df = risk_df.sort_values('sharpe_ev0', ascending=False)
        report.append(risk_df.to_string(index=False))
        report.append("")
        
        # Find best model
        report.append("-" * 80)
        report.append("BEST MODELS BY METRIC")
        report.append("-" * 80)
        
        best_brier = comparison_df.loc[comparison_df['brier_score'].idxmin(), 'model']
        best_roi = comparison_df.loc[comparison_df['roi_ev0'].idxmax(), 'model']
        best_sharpe = comparison_df.loc[comparison_df['sharpe_ev0'].idxmax(), 'model']
        best_calibration = comparison_df.loc[comparison_df['calibration_error'].idxmin(), 'model']
        
        report.append(f"Best Brier Score: {best_brier}")
        report.append(f"Best ROI (EV>=0): {best_roi}")
        report.append(f"Best Sharpe Ratio: {best_sharpe}")
        report.append(f"Best Calibration: {best_calibration}")
        report.append("")
        
        # Market breakdown section
        if include_market_breakdown and self.results:
            report.append("=" * 80)
            report.append("RESULTS BY MARKET")
            report.append("=" * 80)
            report.append("")
            
            try:
                market_comparison = self.compare_models_by_market(
                    min_bets=min_market_bets, 
                    ev_threshold=0
                )
                
                if len(market_comparison) > 0:
                    # Create a simplified ROI comparison table
                    model_names = list(self.results.keys())
                    
                    # Add bet count to market name
                    first_model = model_names[0]
                    bets_col = f'{first_model}_bets'
                    if bets_col in market_comparison.columns:
                        market_comparison['market_with_bets'] = market_comparison.apply(
                            lambda row: f"{row['market']} ({int(row[bets_col])})", axis=1
                        )
                    else:
                        market_comparison['market_with_bets'] = market_comparison['market']
                    
                    roi_cols = ['market_with_bets'] + [f'{m}_roi' for m in model_names] + ['best_model']
                    
                    # Filter to existing columns
                    existing_cols = [c for c in roi_cols if c in market_comparison.columns]
                    roi_table = market_comparison[existing_cols].copy()
                    
                    # Format ROI columns
                    for col in roi_table.columns:
                        if col.endswith('_roi'):
                            roi_table[col] = roi_table[col].apply(
                                lambda x: f"{x:.1f}%" if pd.notna(x) else "N/A"
                            )
                    
                    # Rename columns for cleaner display
                    rename_map = {f'{m}_roi': m for m in model_names}
                    rename_map['market_with_bets'] = 'market (bets)'
                    roi_table = roi_table.rename(columns=rename_map)
                    
                    report.append("ROI by Market (EV >= 0%):")
                    report.append("-" * 80)
                    report.append(roi_table.to_string(index=False))
                    report.append("")
                    
                    # Win rate comparison
                    report.append("Win Rate by Market:")
                    report.append("-" * 80)
                    
                    wr_cols = ['market_with_bets'] + [f'{m}_win_rate' for m in model_names]
                    existing_wr_cols = [c for c in wr_cols if c in market_comparison.columns]
                    wr_table = market_comparison[existing_wr_cols].copy()
                    
                    for col in wr_table.columns:
                        if col.endswith('_win_rate'):
                            wr_table[col] = wr_table[col].apply(
                                lambda x: f"{x:.1f}%" if pd.notna(x) else "N/A"
                            )
                    
                    rename_map_wr = {f'{m}_win_rate': m for m in model_names}
                    rename_map_wr['market_with_bets'] = 'market (bets)'
                    wr_table = wr_table.rename(columns=rename_map_wr)
                    
                    report.append(wr_table.to_string(index=False))
                    report.append("")
                    
                    # Best model summary by market
                    report.append("Best Model by Market:")
                    report.append("-" * 80)
                    
                    best_counts = market_comparison['best_model'].value_counts()
                    for model, count in best_counts.items():
                        if model:
                            markets = market_comparison[market_comparison['best_model'] == model]['market'].tolist()
                            report.append(f"  {model}: {count} markets")
                            report.append(f"    Markets: {', '.join(markets[:5])}")
                            if len(markets) > 5:
                                report.append(f"    ... and {len(markets) - 5} more")
                    report.append("")
                    
                else:
                    report.append(f"No markets with >= {min_market_bets} bets found.")
                    report.append("")
                    
            except Exception as e:
                report.append(f"Error generating market breakdown: {e}")
                report.append("")
        
        report.append("=" * 80)
        
        return "\n".join(report)
    
    def close(self):
        """Close database connection."""
        if self.data_loader:
            self.data_loader.close()


# =============================================================================
# Main Entry Point
# =============================================================================

def get_all_models() -> List[EVModel]:
    """Get all available models for comparison."""
    models = [
        BaselineModel(),
        WeightedSharpModel(),
        ConfidenceAdjustedModel(),
        MarketConsensusModel(),
        PoissonModel(),
        LogNormalModel(),
        KellyModel(),
        EdgeDecayModel(),
        EnsembleModel(),
    ]
    
    # Add calibrated model if sklearn is available
    if HAS_SKLEARN:
        models.append(CalibratedModel())
    
    return models


def main():
    """Main entry point for the model tester."""
    import argparse
    
    parser = argparse.ArgumentParser(description='EV Model Testing Framework')
    parser.add_argument('--min-ev', type=float, default=None,
                        help='Minimum EV percentage filter')
    parser.add_argument('--max-ev', type=float, default=None,
                        help='Maximum EV percentage filter')
    parser.add_argument('--sport', type=str, default=None,
                        help='Filter by sport (NFL, NBA)')
    parser.add_argument('--bookmaker', type=str, default=None,
                        help='Filter by bookmaker')
    parser.add_argument('--market', type=str, default=None,
                        help='Filter by market type')
    parser.add_argument('--min-sample', type=int, default=None,
                        help='Minimum sample size filter')
    parser.add_argument('--limit', type=int, default=None,
                        help='Maximum number of bets to load')
    parser.add_argument('--plot', action='store_true',
                        help='Generate plots')
    parser.add_argument('--save-plots', type=str, default=None,
                        help='Directory to save plots')
    parser.add_argument('--output', type=str, default=None,
                        help='Output file for report')
    parser.add_argument('--by-market', action='store_true',
                        help='Include results breakdown by market type')
    parser.add_argument('--min-market-bets', type=int, default=10,
                        help='Minimum bets per market for breakdown (default: 10)')
    
    args = parser.parse_args()
    
    print("=" * 80)
    print("EV MODEL TESTING FRAMEWORK")
    print("=" * 80)
    print()
    
    # Initialize tester
    tester = ModelTester()
    
    try:
        # Load data
        print("Loading historical bet data...")
        tester.load_data(
            min_ev=args.min_ev,
            max_ev=args.max_ev,
            sport=args.sport,
            bookmaker=args.bookmaker,
            market=args.market,
            min_sample_size=args.min_sample,
            limit=args.limit
        )
        
        if tester.bets is None or len(tester.bets) == 0:
            print("No graded bets found matching criteria.")
            return
        
        # Get all models
        models = get_all_models()
        print(f"\nComparing {len(models)} models:")
        for model in models:
            print(f"  - {model.name}: {model.description}")
        print()
        
        # Run comparison
        comparison_df = tester.compare_models(models)
        
        # Generate report
        report = tester.generate_report(
            comparison_df, 
            include_market_breakdown=args.by_market,
            min_market_bets=args.min_market_bets
        )
        print(report)
        
        # Save report if requested
        if args.output:
            with open(args.output, 'w') as f:
                f.write(report)
            print(f"\nReport saved to {args.output}")
        
        # Generate plots if requested
        if args.plot or args.save_plots:
            if args.save_plots:
                import os
                os.makedirs(args.save_plots, exist_ok=True)
                tester.plot_calibration(save_path=f"{args.save_plots}/calibration.png")
                tester.plot_roi_by_threshold(save_path=f"{args.save_plots}/roi_by_threshold.png")
            else:
                tester.plot_calibration()
                tester.plot_roi_by_threshold()
        
        # Print summary
        print("\n" + "=" * 80)
        print("SUMMARY")
        print("=" * 80)
        
        best_model = comparison_df.loc[comparison_df['roi_ev0'].idxmax()]
        print(f"\nBest performing model by ROI: {best_model['model']}")
        print(f"  ROI (EV>=0): {best_model['roi_ev0']:.2f}%")
        print(f"  Brier Score: {best_model['brier_score']:.4f}")
        print(f"  Calibration Error: {best_model['calibration_error']:.4f}")
        
    finally:
        tester.close()


if __name__ == '__main__':
    main()
