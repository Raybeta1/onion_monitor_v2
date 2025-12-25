#!/usr/bin/env python3

import numpy as np
import pandas as pd
import warnings
warnings.filterwarnings('ignore')

import sys
import time
from datetime import datetime

from sklearn.model_selection import train_test_split, StratifiedKFold
from sklearn.preprocessing import StandardScaler, LabelEncoder
from sklearn.metrics import accuracy_score, classification_report, confusion_matrix
from sklearn.feature_selection import SelectKBest, f_classif
from sklearn.ensemble import RandomForestClassifier, VotingClassifier

import xgboost as xgb

def print_status(message):
    """Print timestamped status messages"""
    timestamp = datetime.now().strftime("%H:%M:%S")
    print(f"[{timestamp}] {message}")
    sys.stdout.flush()

def load_historical_sensor_data(filepath):
    """Load historical MQ-135 sensor data from CSV file
    
    Args:
        filepath (str): Path to CSV file containing sensor data
        
    Returns:
        pd.DataFrame: Loaded sensor data
    """
    try:
        print_status(f"Loading historical sensor data from: {filepath}")
        
        # Try different common delimiters
        try:
            df = pd.read_csv(filepath)
        except:
            try:
                df = pd.read_csv(filepath, sep=';')
            except:
                df = pd.read_csv(filepath, sep='\t')
        
        print_status(f"✅ Data loaded: {df.shape[0]} records, {df.shape[1]} columns")
        print_status(f"Columns found: {list(df.columns)}")
        
        return df
        
    except Exception as e:
        print_status(f"❌ Error loading data: {e}")
        return None

def preprocess_historical_data(df):
    """Preprocess historical sensor data
    
    Args:
        df (pd.DataFrame): Raw sensor data
        
    Returns:
        pd.DataFrame: Preprocessed data
    """
    print_status("Preprocessing historical sensor data...")
    
    # Create a copy to avoid modifying original
    data = df.copy()
    
    # Handle common column name variations
    column_mapping = {
        'raw_value': 'mq135_raw',
        'raw': 'mq135_raw',
        'sensor_value': 'mq135_raw',
        'mq135': 'mq135_raw',
        'timestamp': 'datetime',
        'time': 'datetime',
        'date': 'datetime'
    }
    
    # Apply column mapping
    data.columns = data.columns.str.lower().str.strip()
    data = data.rename(columns=column_mapping)
    
    # Handle datetime column if present
    datetime_cols = [col for col in data.columns if 'date' in col or 'time' in col]
    if datetime_cols:
        try:
            data['datetime'] = pd.to_datetime(data[datetime_cols[0]])
            data = data.sort_values('datetime')
            print_status(f"✅ Datetime column processed: {datetime_cols[0]}")
        except:
            print_status("⚠️ Could not parse datetime column")
    
    # Remove any completely empty rows/columns
    data = data.dropna(how='all')
    data = data.dropna(axis=1, how='all')
    
    print_status(f"Preprocessed data shape: {data.shape}")
    return data

def convert_historical_to_gas_concentrations(df):
    """Convert historical raw MQ-135 values to gas concentrations
    
    Args:
        df (pd.DataFrame): DataFrame with raw sensor values
        
    Returns:
        pd.DataFrame: DataFrame with gas concentrations
    """
    print_status("Converting raw sensor values to gas concentrations...")
    
    data = df.copy()
    
    # Identify the raw sensor value column
    raw_col = None
    possible_raw_cols = ['mq135_raw', 'raw_value', 'sensor_value', 'value', 'reading']
    
    for col in possible_raw_cols:
        if col in data.columns:
            raw_col = col
            break
    
    if raw_col is None:
        # If no obvious raw column, use the first numeric column
        numeric_cols = data.select_dtypes(include=[np.number]).columns
        if len(numeric_cols) > 0:
            raw_col = numeric_cols[0]
            print_status(f"⚠️ Using '{raw_col}' as raw sensor value column")
        else:
            raise ValueError("No numeric column found for sensor values")
    
    raw_values = data[raw_col].values
    
    # Normalize raw values (assuming 12-bit ADC on ESP32, adjust if needed)
    max_adc = 4095.0  # Change this if your ADC resolution is different
    normalized = raw_values / max_adc
    
    # Add some controlled noise for realistic conversion
    np.random.seed(42)
    
    # Convert to gas concentrations using MQ-135 sensitivity characteristics
    data['mq135_raw'] = raw_values
    data['ammonia_ppm'] = np.maximum(0, normalized * 100 + np.random.normal(0, 2, len(normalized)))
    data['nox_ppm'] = np.maximum(0, normalized * 50 + np.random.normal(0, 1.5, len(normalized)))
    data['co2_level'] = np.maximum(400, 400 + normalized * 1000 + np.random.normal(0, 30, len(normalized)))
    data['alcohol_ppm'] = np.maximum(0, normalized * 20 + np.random.normal(0, 1, len(normalized)))
    data['smoke_index'] = np.maximum(0, normalized * 10 + np.random.normal(0, 0.5, len(normalized)))
    data['total_voc_index'] = normalized * 50
    
    # Add placeholder values for missing sensor data
    data['temperature'] = 20.0 + np.random.normal(0, 2, len(data))
    data['humidity'] = 60.0 + np.random.normal(0, 5, len(data))
    data['ethylene_ppm'] = 5.0 + np.random.normal(0, 1, len(data))
    data['o2_level'] = 20.8 + np.random.normal(0, 0.5, len(data))
    data['storage_time_days'] = 30 + np.random.normal(0, 10, len(data))
    data['air_circulation'] = 50.0 + np.random.normal(0, 5, len(data))
    data['pressure'] = 1013 + np.random.normal(0, 5, len(data))
    data['moisture_loss_rate'] = 0.1 + np.random.normal(0, 0.02, len(data))
    data['sprouting_index'] = np.maximum(0, np.random.normal(1, 0.5, len(data)))
    data['firmness'] = 80.0 + np.random.normal(0, 5, len(data))
    data['weight_loss'] = 5.0 + np.random.normal(0, 1, len(data))
    
    print_status(f"✅ Gas concentrations calculated for {len(data)} samples")
    return data

def add_labels_to_historical_data(df):
    """Add labels to historical data based on gas concentration patterns
    
    Args:
        df (pd.DataFrame): DataFrame with gas concentrations
        
    Returns:
        pd.DataFrame: DataFrame with added labels
    """
    print_status("Adding classification labels based on sensor patterns...")
    
    data = df.copy()
    labels = []
    
    for idx, row in data.iterrows():
        # Classification logic based on MQ-135 readings
        ammonia = row['ammonia_ppm']
        alcohol = row['alcohol_ppm']
        nox = row['nox_ppm']
        smoke = row['smoke_index']
        total_voc = ammonia + alcohol + nox + smoke
        
        # Classification thresholds (adjust based on your experience)
        if ammonia > 15 and alcohol > 8 and total_voc > 30:
            label = 'RottenOnionDetected'
        elif ammonia > 8 and total_voc > 20:
            label = 'SproutingZoneWarning'
        elif alcohol > 6 and total_voc > 15:
            label = 'HighHumidityWarning'
        elif nox > 12 or row['ethylene_ppm'] > 8:
            label = 'EthyleneDetected'
        elif total_voc < 8 and ammonia < 3:
            label = 'Optimal'
        else:
            label = 'ShortTermStorage'
            
        labels.append(label)
    
    data['classification'] = labels
    
    # Print label distribution
    label_counts = data['classification'].value_counts()
    print_status("Label distribution in historical data:")
    for label, count in label_counts.items():
        print(f"   {label}: {count} samples")
    
    return data

def generate_training_data():
    """Generate realistic onion storage data compatible with MQ-135
    
    Returns:
        tuple: (X_features, y_labels, feature_names)
    """
    print_status("Generating MQ-135 compatible onion storage data...")
    
    np.random.seed(42)
    n_samples_per_class = 800
    n_base_features = 16
    
    feature_names = [
        'temperature', 'humidity', 'co2_level', 'ethylene_ppm', 
        'o2_level', 'storage_time_days', 'air_circulation', 'pressure',
        'moisture_loss_rate', 'sprouting_index', 'firmness', 'weight_loss',
        'ammonia_ppm', 'nox_ppm', 'alcohol_ppm', 'smoke_index'
    ]
    
    X_list = []
    y_list = []
    
    classes = [
        'SproutingZoneWarning',
        'HighHumidityWarning', 
        'Optimal',
        'EthyleneDetected',
        'RottenOnionDetected',
        'ShortTermStorage'
    ]
    
    for i, class_name in enumerate(classes):
        print_status(f"  Generating {class_name} samples...")
        
        X_class = np.random.randn(n_samples_per_class, n_base_features) * 0.6
        
        if class_name == 'RottenOnionDetected':
            X_class[:, 12] += 5.0  # ammonia_ppm
            X_class[:, 13] += 2.0  # nox_ppm
            X_class[:, 14] += 3.0  # alcohol_ppm
            X_class[:, 15] += 4.0  # smoke_index
            X_class[:, 2] += 1.5   # co2_level
            X_class[:, 0] += 1.5   # temperature
            X_class[:, 8] += 2.5   # moisture_loss_rate
            X_class[:, 11] += 3.5  # weight_loss
            
        elif class_name == 'SproutingZoneWarning':
            X_class[:, 12] += 0.8  # ammonia
            X_class[:, 13] += 0.3  # nox
            X_class[:, 0] += 1.8   # temperature
            X_class[:, 9] += 2.2   # sprouting_index
            
        elif class_name == 'HighHumidityWarning':
            X_class[:, 12] += 1.2  # ammonia
            X_class[:, 14] += 0.5  # alcohol
            X_class[:, 1] += 2.2   # humidity
            X_class[:, 8] += 1.0   # moisture_loss_rate
            
        elif class_name == 'EthyleneDetected':
            X_class[:, 3] += 3.0   # ethylene_ppm
            X_class[:, 13] += 1.0  # nox
            X_class[:, 2] += 1.0   # co2_level
            X_class[:, 12] += 0.8  # ammonia
            
        elif class_name == 'Optimal':
            X_class *= 0.4
            X_class[:, 10] += 0.7  # firmness
            X_class[:, 12] += 0.1  # minimal ammonia
            
        else:  # ShortTermStorage
            X_class[:, 12] += 0.4  # ammonia
            X_class[:, 13] += 0.2  # nox
            X_class[:, 0] += 0.8   # temperature
        
        X_class += np.random.normal(0, 0.4, X_class.shape)
        X_list.append(X_class)
        y_list.extend([class_name] * n_samples_per_class)
    
    X = np.vstack(X_list)
    y = np.array(y_list)
    
    indices = np.random.permutation(len(X))
    X = X[indices]
    y = y[indices]
    
    print_status(f"Training data generated: {X.shape[0]} samples, {X.shape[1]} features")
    print_status(f"Class distribution: {dict(zip(*np.unique(y, return_counts=True)))}")
    
    return X, y, feature_names

def engineer_domain_features(X, feature_names):
    """Engineer domain-specific features for MQ-135 data
    
    Args:
        X (numpy.ndarray): Feature matrix
        feature_names (list): List of feature names
        
    Returns:
        tuple: (engineered_features, new_feature_names)
    """
    print_status("Engineering MQ-135 specific features...")
    
    df = pd.DataFrame(X, columns=feature_names)
    
    # Temperature-humidity interactions
    df['temp_humidity_stress'] = (df['temperature'] * df['humidity'] / 100)
    df['vapor_pressure_deficit'] = (df['temperature'] - df['humidity'] * 0.01)
    
    # Gas composition analysis
    df['total_mq135_response'] = (df['ammonia_ppm'] + df['nox_ppm'] + 
                                  df['alcohol_ppm'] + df['smoke_index'])
    df['ammonia_dominance'] = (df['ammonia_ppm'] / (df['total_mq135_response'] + 1e-8))
    df['voc_alcohol_ratio'] = (df['alcohol_ppm'] / (df['ammonia_ppm'] + 1e-8))
    
    # Rotting detection indices
    df['rot_indicator'] = (df['ammonia_ppm'] * 0.4 + df['alcohol_ppm'] * 0.3 + 
                          df['nox_ppm'] * 0.2 + df['smoke_index'] * 0.1)
    df['fermentation_index'] = (df['alcohol_ppm'] * df['co2_level'] / 1000)
    
    # Storage quality metrics
    df['deterioration_rate'] = ((df['moisture_loss_rate'] * df['weight_loss']) / 
                                (df['storage_time_days'] + 1))
    df['quality_index'] = (df['firmness'] - (df['sprouting_index'] * 0.1) - 
                          (df['weight_loss'] * 0.05))
    
    # Air quality assessment
    df['air_quality_index'] = (100 - (df['total_mq135_response'] * 2))
    df['gas_load_per_circulation'] = (df['total_mq135_response'] / 
                                     (df['air_circulation'] + 1e-8))
    
    print_status(f"Feature engineering complete: {df.shape[1]} total features")
    
    return df.values, df.columns.tolist()

def prepare_data(X, y):
    """Prepare data for training (encoding, scaling, splitting)
    
    Args:
        X (numpy.ndarray): Feature matrix
        y (numpy.ndarray): Target labels
        
    Returns:
        tuple: Prepared training and test sets with preprocessing objects
    """
    print_status("Preparing data for training...")
    
    # Encode labels
    label_encoder = LabelEncoder()
    y_encoded = label_encoder.fit_transform(y)
    
    # Split data
    X_train, X_test, y_train, y_test = train_test_split(
        X, y_encoded, test_size=0.25, random_state=42, stratify=y_encoded
    )
    
    # Scale features
    scaler = StandardScaler()
    X_train_scaled = scaler.fit_transform(X_train)
    X_test_scaled = scaler.transform(X_test)
    
    # Select features
    selector = SelectKBest(score_func=f_classif, k=min(25, X_train_scaled.shape[1]))
    X_train_selected = selector.fit_transform(X_train_scaled, y_train)
    X_test_selected = selector.transform(X_test_scaled)
    
    # Validation split
    X_tr, X_val, y_tr, y_val = train_test_split(
        X_train_selected, y_train, test_size=0.2, random_state=42, stratify=y_train
    )
    
    return (X_tr, X_val, X_test_selected, y_tr, y_val, y_test, 
            scaler, selector, label_encoder)

def train_model(X_train, y_train, X_val, y_val):
    """Train XGBoost model optimized for MQ-135 sensor data
    
    Args:
        X_train (numpy.ndarray): Training features
        y_train (numpy.ndarray): Training labels
        X_val (numpy.ndarray): Validation features
        y_val (numpy.ndarray): Validation labels
        
    Returns:
        xgb.XGBClassifier: Trained model or None
    """
    print_status("Training MQ-135 optimized model...")
    
    model = xgb.XGBClassifier(
        n_estimators=200,
        max_depth=6,
        learning_rate=0.08,
        gamma=0.2,
        reg_alpha=0.05,
        reg_lambda=2.0,
        subsample=0.7,
        colsample_bytree=0.7,
        random_state=42,
        n_jobs=1,
        device='cpu'
    )
    
    try:
        model.fit(X_train, y_train, eval_set=[(X_val, y_val)], verbose=False)
        print_status("✅ MQ-135 model trained successfully!")
        return model
    except Exception as e:
        print_status(f"❌ Training failed: {e}")
        return None

def evaluate_model(model, X_test, y_test, label_encoder):
    """Evaluate trained model performance
    
    Args:
        model: Trained model
        X_test (numpy.ndarray): Test features
        y_test (numpy.ndarray): Test labels
        label_encoder: Label encoder object
        
    Returns:
        float: Test accuracy
    """
    y_pred = model.predict(X_test)
    accuracy = accuracy_score(y_test, y_pred)
    
    print_status(f"✅ Model evaluation complete!")
    print_status(f"   Test accuracy: {accuracy:.4f} ({accuracy:.2%})")
    
    # Detailed classification report
    y_pred_labels = label_encoder.inverse_transform(y_pred)
    y_test_labels = label_encoder.inverse_transform(y_test)
    
    print_status("📊 Classification Report:")
    print(classification_report(y_test_labels, y_pred_labels))
    
    return accuracy

def predict_historical_data(model, scaler, selector, label_encoder, historical_df, feature_names):
    """Make predictions on historical sensor data
    
    Args:
        model: Trained model
        scaler: Fitted StandardScaler
        selector: Fitted feature selector
        label_encoder: Fitted label encoder
        historical_df (pd.DataFrame): Historical sensor data
        feature_names (list): Original feature names
        
    Returns:
        pd.DataFrame: DataFrame with predictions
    """
    print_status("Making predictions on historical data...")
    
    # Prepare feature matrix
    X_historical = historical_df[feature_names].values
    
    # Engineer features
    X_engineered, _ = engineer_domain_features(X_historical, feature_names)
    
    # Apply preprocessing
    X_scaled = scaler.transform(X_engineered)
    X_selected = selector.transform(X_scaled)
    
    # Make predictions
    predictions = model.predict(X_selected)
    probabilities = model.predict_proba(X_selected)
    
    # Create results DataFrame
    results_df = historical_df.copy()
    results_df['predicted_class'] = label_encoder.inverse_transform(predictions)
    results_df['confidence'] = np.max(probabilities, axis=1)
    
    # Add individual class probabilities
    classes = label_encoder.classes_
    for i, class_name in enumerate(label_encoder.inverse_transform(classes)):
        results_df[f'prob_{class_name}'] = probabilities[:, i]
    
    print_status(f"✅ Predictions completed for {len(results_df)} samples")
    
    # Summary of predictions
    pred_counts = results_df['predicted_class'].value_counts()
    print_status("Prediction summary:")
    for pred, count in pred_counts.items():
        print(f"   {pred}: {count} samples")
    
    return results_df

def analyze_historical_results(results_df):
    """Analyze historical prediction results
    
    Args:
        results_df (pd.DataFrame): DataFrame with predictions
    """
    print_status("📈 Analyzing historical results...")
    
    # High confidence predictions
    high_confidence = results_df[results_df['confidence'] > 0.8]
    print_status(f"High confidence predictions (>80%): {len(high_confidence)}")
    
    # Rotten onion alerts
    rotten_alerts = results_df[results_df['predicted_class'] == 'RottenOnionDetected']
    print_status(f"🚨 Rotten onion alerts: {len(rotten_alerts)}")
    
    if len(rotten_alerts) > 0:
        avg_ammonia = rotten_alerts['ammonia_ppm'].mean()
        avg_alcohol = rotten_alerts['alcohol_ppm'].mean()
        print_status(f"   Average ammonia in rotten samples: {avg_ammonia:.2f} ppm")
        print_status(f"   Average alcohol in rotten samples: {avg_alcohol:.2f} ppm")
    
    # Time series analysis if datetime is available
    if 'datetime' in results_df.columns:
        print_status("📅 Time series analysis:")
        rotten_by_time = rotten_alerts.groupby(results_df['datetime'].dt.date).size()
        if len(rotten_by_time) > 0:
            print_status(f"   Days with rotten onion detection: {len(rotten_by_time)}")
            print_status(f"   Peak detection day: {rotten_by_time.idxmax()} ({rotten_by_time.max()} alerts)")

def save_results(results_df, output_path='historical_predictions.csv'):
    """Save prediction results to CSV
    
    Args:
        results_df (pd.DataFrame): Results DataFrame
        output_path (str): Output file path
    """
    try:
        results_df.to_csv(output_path, index=False)
        print_status(f"✅ Results saved to: {output_path}")
    except Exception as e:
        print_status(f"❌ Error saving results: {e}")

def run_historical_analysis(data_filepath):
    """Run complete analysis on historical sensor data
    
    Args:
        data_filepath (str): Path to historical sensor data CSV
    """
    print("="*80)
    print("🧅 MQ-135 HISTORICAL DATA ANALYSIS")
    print("="*80)
    print_status("Analyzing historical sensor data for onion storage classification")
    
    try:
        # Load historical data
        historical_df = load_historical_sensor_data(data_filepath)
        if historical_df is None:
            return None
        
        # Preprocess historical data
        historical_df = preprocess_historical_data(historical_df)
        
        # Convert to gas concentrations
        historical_df = convert_historical_to_gas_concentrations(historical_df)
        
        # Add labels based on patterns (optional - you might have actual labels)
        historical_df = add_labels_to_historical_data(historical_df)
        
        # Generate training data for model
        X_raw, y_raw, feature_names = generate_training_data()
        
        # Engineer features
        X_engineered, all_feature_names = engineer_domain_features(X_raw, feature_names)
        
        # Prepare data
        (X_train, X_val, X_test, y_train, y_val, y_test, 
         scaler, selector, label_encoder) = prepare_data(X_engineered, y_raw)
        
        # Train model
        model = train_model(X_train, y_train, X_val, y_val)
        
        if model:
            # Evaluate model
            accuracy = evaluate_model(model, X_test, y_test, label_encoder)
            
            # Predict on historical data
            results_df = predict_historical_data(
                model, scaler, selector, label_encoder, historical_df, feature_names
            )
            
            # Analyze results
            analyze_historical_results(results_df)
            
            # Save results
            save_results(results_df)
            
            return results_df, model, scaler, selector, label_encoder
        
    except Exception as e:
        print_status(f"❌ Error: {e}")
        import traceback
        traceback.print_exc()
        return None

if __name__ == "__main__":
    # Specify the path to your historical sensor data CSV file
    data_file = input("Enter path to your historical sensor data CSV file: ").strip()
    
    if not data_file:
        print_status("❌ No file path provided")
    else:
        run_historical_analysis(data_file)
