from app.review_sources.providers._adapter import LegacyExtractorConnector, UploadOnlyConnector
from app.review_sources.providers.ajio import AjioConnector
from app.review_sources.providers.aliexpress import AliExpressConnector
from app.review_sources.providers.amazon import AmazonConnector
from app.review_sources.providers.apple_app_store import AppleAppStoreConnector
from app.review_sources.providers.bestbuy import BestBuyConnector
from app.review_sources.providers.ebay import EbayConnector
from app.review_sources.providers.etsy import EtsyConnector
from app.review_sources.providers.flipkart import FlipkartConnector
from app.review_sources.providers.g2 import G2Connector
from app.review_sources.providers.google_maps import GoogleMapsConnector
from app.review_sources.providers.google_play import GooglePlayConnector
from app.review_sources.providers.mamaearth import MamaearthConnector
from app.review_sources.providers.myntra import MyntraConnector
from app.review_sources.providers.newegg import NeweggConnector
from app.review_sources.providers.steam import SteamConnector
from app.review_sources.providers.target import TargetConnector
from app.review_sources.providers.trustpilot import TrustpilotConnector
from app.review_sources.providers.walmart import WalmartConnector
from app.review_sources.providers.wordpress import WordPressConnector
from app.review_sources.providers.yelp import YelpConnector

ALL_CONNECTOR_CLASSES = (
    AmazonConnector,
    FlipkartConnector,
    EbayConnector,
    WalmartConnector,
    TargetConnector,
    BestBuyConnector,
    NeweggConnector,
    AliExpressConnector,
    EtsyConnector,
    AjioConnector,
    MyntraConnector,
    MamaearthConnector,
    GooglePlayConnector,
    AppleAppStoreConnector,
    SteamConnector,
    G2Connector,
    WordPressConnector,
    TrustpilotConnector,
    YelpConnector,
    GoogleMapsConnector,
)

__all__ = [
    "LegacyExtractorConnector",
    "UploadOnlyConnector",
    "AjioConnector",
    "MyntraConnector",
    "MamaearthConnector",
    "AmazonConnector",
    "FlipkartConnector",
    "EbayConnector",
    "WalmartConnector",
    "TargetConnector",
    "BestBuyConnector",
    "NeweggConnector",
    "AliExpressConnector",
    "EtsyConnector",
    "GooglePlayConnector",
    "AppleAppStoreConnector",
    "SteamConnector",
    "G2Connector",
    "WordPressConnector",
    "TrustpilotConnector",
    "YelpConnector",
    "GoogleMapsConnector",
    "ALL_CONNECTOR_CLASSES",
]
